// Run after host/build. This only uses a disposable checkout, user, state and
// the pinned BloodCode offline provider. No personal provider binary is used.
import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import { once } from "node:events"
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { createInterface } from "node:readline"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { connect, serviceHome } from "../service.mjs"
import { checkBridge, checkInterruptedHandshake, checkRemote } from "./connection.mjs"
import { checkSearch, checkConcurrentSearch, installSearchGate } from "./search.mjs"
import { applyChatFrame, checkChatStream, measureChatStream } from "./chat.mjs"
import { checkIdle } from "./idle.mjs"

const project = fileURLToPath(new URL("../../", import.meta.url))
const out = resolve(process.env.BLOODOS_OUT || join(project, "out"))
const fixture = readFileSync(join(out, "test-only/stand-in.mjs"), "utf8")
const temp = realpathSync(mkdtempSync(join(tmpdir(), "bloodos-check-")))
const root = join(temp, "checkout")
const bin = join(temp, "bin")
const user = join(temp, "user")
for (const path of [bin, user, root]) mkdirSync(path)
for (const name of Object.keys(process.env)) delete process.env[name]
Object.assign(process.env, {
    PATH: bin + ":/usr/bin:/bin", USER: "fixture", HOME: user, LANG: "C.UTF-8", SHELL: "/bin/bash",
    BLOODOS_HOME: join(temp, "state"), BLOODOS_SERVER: join(out, "bloodcode"), BLOODOS_MODEL: "stand-in",
    GIT_CONFIG_NOSYSTEM: "1", GIT_TERMINAL_PROMPT: "0",
})
const home = serviceHome(root)
const runtime = () => JSON.parse(readFileSync(join(home, "userdata/server-runtime.json"), "utf8"))
const clients = new Set()
function client(readOnly = false, preload) {
    const child = spawn(process.execPath, [...(preload ? ["--import", preload] : []),
        join(out, "host/client.mjs"), "--workspace", root, ...(readOnly ? ["--read-only"] : [])],
        { cwd: root, stdio: ["pipe", "pipe", "inherit"] })
    clients.add(child)
    child.on("exit", () => clients.delete(child))
    const queue = []
    const lines = createInterface({ input: child.stdout })
    lines.on("line", line => queue.push(JSON.parse(line)))
    const take = async match => {
        for (let i = 0; i < 500; i++) {
            const index = queue.findIndex(match)
            if (index >= 0) return queue.splice(index, 1)[0]
            if (child.exitCode != null) break
            await delay(20)
        }
        throw Error("Missing host reply: " + match + " pending " + JSON.stringify(queue).slice(0, 400))
    }
    let seq = 0
    const rpc = async (op, args = {}, code) => {
        const id = ++seq
        child.stdin.write(JSON.stringify({ id, op, ...args }) + "\n")
        const msg = await take(m => m.id === id)
        assert.equal(msg.ok, !code, op + " " + JSON.stringify(msg))
        if (code) assert.equal(msg.code, code)
        return msg
    }
    return { rpc, take, async close() { child.stdin.end(); await once(child, "exit") } }
}

async function reattachDuringRefresh(chat) {
    // The first attach reads history and starts the live subscription. Signal
    // a refresh and fail its read with and without a superseding attach.
    const shim = join(temp, "chat-refresh.mjs")
    writeFileSync(shim, `
globalThis.WebSocket = class extends WebSocket {
    reads = 0
    send(data) {
        const { tag, id, _tag, requestId } = JSON.parse(data)
        const emit = frame => this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(frame) }))
        const mark = probe => process.stdout.write(JSON.stringify({ probe }) + "\\n")
        if (tag === "orchestration.subscribeThread") {
            if (++this.reads === 2) {
                this.watch = id
                setImmediate(() => emit({ _tag: "Chunk", requestId: id, values: [{ kind: "change" }] }))
            } else if (this.reads === 3) {
                this.held = id
                mark("held")
                return
            } else if (this.reads > 3 && !this.held) mark("retry")
        } else if (_tag === "Interrupt" && requestId === this.watch) {
            mark("stopped")
        } else if (tag === "projects.readFile" && this.held) {
            emit({ _tag: "Exit", requestId: this.held, exit: { _tag: "Failure", cause: [] } })
            this.held = undefined
        }
        super.send(data)
    }
}
`)
    const hold = async observer => {
        await observer.take(m => m.event === "ready")
        await observer.rpc("chat.attach", { ...chat, chatDeltas: true })
        const { sequence, ...initial } = await observer.take(m => m.event === "chat.state")
        assert.equal(sequence, 1)
        await observer.take(m => m.probe === "held")
        return initial
    }
    const result = m => m.probe || m.event === "chat.error"
    const current = client(true, shim)
    await hold(current)
    await current.rpc("file.read", { path: "one.txt" })
    assert.equal((await current.take(result)).probe, "stopped")
    const error = await current.take(result)
    assert.equal(error.event, "chat.error")
    assert.equal(error.session, chat.session)
    await current.close()

    const observer = client(true, shim)
    const initial = await hold(observer)
    await observer.rpc("chat.attach", chat)
    assert.deepEqual(await observer.take(m => m.event === "chat.state"), initial)
    await observer.rpc("file.read", { path: "one.txt" })
    const next = await observer.take(result)
    assert.equal(next.probe, "retry", "a superseded read failure ended the fresh subscription")
    return observer
}

async function checkTerminalInterruption() {
    // Interrupt a real viewer on resize without killing the PTY or the relay.
    // Reject one retry. Separate synthetic handles model failed PTY launches.
    const shim = join(temp, "interrupt.mjs")
    writeFileSync(shim, `
globalThis.WebSocket = class extends WebSocket {
    send(data) {
        const { tag, id, payload } = JSON.parse(data)
        const emit = frame => this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(frame) }))
        if (tag === "terminal.attach") {
            if (payload.terminalId.startsWith("failed-")) {
                const error = "No usable shell was found."
                const failed = payload.terminalId === "failed-launch" ? { type: "error", message: error }
                    : { type: "snapshot", snapshot: { status: "error", pid: null, history: "", error } }
                // Later values in this same batch must be ignored after cancellation.
                setImmediate(() => emit({ _tag: "Chunk", requestId: id, values: [
                    failed, { type: "snapshot", snapshot: { status: "running", history: "stale" } },
                ] }))
                return
            }
            if (this.interrupted) {
                this.interrupted = false
                setImmediate(() => emit({ _tag: "Exit", requestId: id, exit: { _tag: "Failure", cause: [] } }))
                return
            }
            this.viewer = id
        } else if (tag === "terminal.resize") {
            super.send(JSON.stringify({ _tag: "Interrupt", requestId: this.viewer }))
            emit({ _tag: "Exit", requestId: this.viewer, exit: { _tag: "Success" } })
            this.interrupted = true
        }
        super.send(data)
    }
}
`)
    const c = client(false, shim)
    await c.take(m => m.event === "ready")
    const term = { session: "interrupted" }
    const ended = () => c.take(m => m.event === "terminal.error" || m.event === "terminal.exit")
    const opened = await c.rpc("terminal.open", term)
    await c.take(m => m.event === "terminal.output" && m.reset)
    await c.rpc("terminal.input", { ...term, data: "x=321; echo live-$x\r" })
    await c.take(m => m.event === "terminal.output" && m.data.includes("live-321"))
    await c.rpc("terminal.resize", term)
    const lost = await ended()
    assert.equal(lost.event, "terminal.error")
    assert.equal(lost.stream, opened.id)
    assert.equal(lost.session, term.session)
    await c.rpc("terminal.input", { ...term, data: "exit\r" }, "detached")
    const failed = await c.rpc("terminal.attach", term)
    const refusal = await ended()
    assert.equal(refusal.event, "terminal.error")
    assert.equal(refusal.stream, failed.id)
    await c.rpc("terminal.resize", term, "detached")
    for (const session of ["failed-launch", "failed-snapshot"]) {
        const { id } = await c.rpc("terminal.attach", { session })
        assert.deepEqual(await ended(), { event: "terminal.exit", session, stream: id,
            error: "The host could not start the shell." })
    }
    assert.ok((await c.rpc("sessions.list")).terminals.some(t => t.session === term.session))
    const resumed = await c.rpc("terminal.attach", term)
    const reset = await c.take(m => m.event === "terminal.output" && m.reset)
    assert.equal(reset.stream, resumed.id)
    assert.match(reset.data, /live-321/)
    await c.rpc("terminal.input", { ...term, data: "echo resumed-$x; exit\r" })
    await c.take(m => m.event === "terminal.output" && m.data.includes("resumed-321"))
    assert.deepEqual(await ended(), { event: "terminal.exit", session: term.session, stream: resumed.id })
    await c.close()
    console.log("ok   interrupted PTY stream, rejected retry, failed launch and explicit exit")
}

async function checkTerminalReplies(first) {
    const second = client()
    await second.take(m => m.event === "ready")
    const term = { session: "answers" }
    await first.rpc("terminal.open", term)
    await second.rpc("terminal.attach", term)
    // The attach RPC returns before the server starts streaming to that viewer.
    for (const c of [first, second])
        await c.take(m => m.event === "terminal.output" && m.session === term.session && m.reset)
    const input = (c, data, reply) => c.rpc("terminal.input", { ...term, data, reply })
    async function query(c) {
        let output = ""
        while (!output.includes("\x1b[6n")) {
            const chunk = await c.take(m => m.event === "terminal.output" && m.session === term.session && !m.reset)
            output += chunk.data
        }
    }

    // Ask twice in raw mode. A newline from a viewer ends each capture, so
    // checking the entire input stream needs no timeout for a second answer.
    await input(first, 'stty raw -echo; for n in 1 2; do printf "\\033[6n"; ' +
        'IFS= read -r bytes; printf %s "$bytes" > "$HOME/answers$n"; done; exit\r')
    await Promise.all([query(first), query(second)])
    const answer = "\x1b[2;3R", other = "\x1b[4;5R"
    await input(first, answer, true)
    await input(second, other, true)
    await input(first, "A")
    await input(second, "B", false)
    await input(second, "C", "false") // Only a boolean true selects a responder.
    await input(second, answer) // Pasted bytes can look exactly like a reply.
    await first.rpc("terminal.detach", term)
    await first.rpc("sessions.list") // Flush the detach before the next query.
    await input(second, "\n")
    await query(second)
    assert.equal(readFileSync(join(user, "answers1"), "utf8"), answer + "ABC" + answer)
    await input(second, other, true)
    await input(second, "\n")
    await second.take(m => m.event === "terminal.exit" && m.session === term.session)
    assert.equal(readFileSync(join(user, "answers2"), "utf8"), other)
    await second.close()
    console.log("ok   one PTY query response, ordinary input from both viewers and responder handoff on detach")
}

async function checkPendingProvider(c, term) {
    const gate = join(user, "hold-provider")
    const started = join(user, "provider-started")
    const marker = join(user, "pty-during-provider")
    async function wait(path) {
        for (let i = 0; i < 200 && !existsSync(path); i++) await delay(15)
        assert.ok(existsSync(path), "Timed out waiting for " + path)
    }
    writeFileSync(gate, "")
    const chat = { session: "fixture" }
    const sent = c.rpc("chat.send", { ...chat, text: "Cancel at setup" }, "send_cancelled")
    // Observe an early failure immediately and propagate it below after cleanup.
    sent.catch(() => {})
    try {
        await wait(started)
        // Simulate an older desktop trying to reopen this thread before it
        // exists. The attach stays ordered without blocking file or PTY work.
        const attach = c.rpc("chat.attach", chat, "OrchestrationV2GetThreadProjectionError")
        attach.catch(() => {})
        const reads = Promise.all(Array.from({ length: 13 }, () => c.rpc("chat.detach", chat)))
        reads.catch(() => {})
        await c.rpc("chat.detach", chat, "busy")
        const other = Array.from({ length: 7 }, (_, i) => ({ session: "pending-" + i }))
        const waiting = Promise.all(other.map(r => c.rpc("chat.send", { ...r, text: "Wait" }, "send_cancelled")))
        waiting.catch(() => {})
        await c.rpc("chat.send", { session: "ninth", text: "Too many" }, "busy")
        await c.rpc("terminal.input", { ...term, data: 'touch "$HOME/pty-during-provider"\r' })
        await wait(marker)
        assert.equal((await c.rpc("file.read", { path: "one.txt" })).text, "💡\n")
        await c.rpc("chat.stop", chat)
        await Promise.all(other.map(r => c.rpc("chat.stop", r)))
        await waiting
        await attach
        await reads
        assert.match((await sent).error, /Stopped before sending/)
        assert.equal((await c.rpc("sessions.list")).chats.length, 0)
    } finally { rmSync(gate, { force: true }) }
    console.log("ok   held provider discovery, queued attach, bounded sends, live PTY, read and stop before dispatch")
}

async function run() {
    checkChatStream()
    measureChatStream()
    checkRemote(out, temp)
    symlinkSync(process.execPath, join(bin, "node"))
    checkBridge(project, temp)
    copyFileSync(join(project, "host/test/provider.mjs"), join(bin, "provider.mjs"))
    const modified = fixture.replace('  tell("turn/started"', '  await interject(send, threadId, turnId, cwd);\n  tell("turn/started"')
        .replace('  const { id, method, params', '  respond(JSON.parse(line));\n  const { id, method, params')
    assert.match(modified, /await interject/)
    writeFileSync(join(bin, "fixture.mjs"), 'import { interject, respond } from "./provider.mjs"\n' + modified)
    for (const name of ["codex", "claude"]) {
        writeFileSync(join(bin, name), `#!/bin/sh
if [ "${name}" = codex ] && [ "$1" = --version ] && [ -f "$HOME/hold-provider" ]; then
    touch "$HOME/provider-started"
    n=0
    while [ -e "$HOME/hold-provider" ] && [ "$n" -lt 160 ]; do sleep .05; n=$((n+1)); done
fi
exec node "$(dirname "$0")/fixture.mjs" ${name} "$@"
`, { mode: 0o700 })
    }
    const git = (...args) => execFileSync("git", ["-C", root, ...args])
    git("init", "-q")
    const path = "one.txt"
    writeFileSync(join(root, path), "hello ☃\n")
    git("add", path)
    git("-c", "user.name=Check", "-c", "user.email=check@example.invalid", "commit", "-qm", "base")
    writeFileSync(join(root, "binary"), Buffer.from([0, 1]))
    writeFileSync(join(root, "large"), Buffer.alloc(1048577, 65))
    writeFileSync(join(temp, "private"), "outside")
    symlinkSync(join(temp, "private"), join(root, "escape"))
    installSearchGate(bin)
    let c = client()
    assert.deepEqual(await c.take(m => m.event === "ready"), { event: "ready", workspace: root, readOnly: false })
    checkInterruptedHandshake(out, temp, root)
    const pid = runtime().pid
    assert.equal(statSync(join(home, "userdata/secrets/bloodos-operator.json")).mode & 0o777, 0o600)
    assert.ok((await c.rpc("file.search", { query: "one" })).paths.includes(path))
    await checkSearch(c, root)
    const first = await c.rpc("file.read", { path })
    assert.equal(first.text, "hello ☃\n")
    await c.rpc("file.read", { path: "escape" }, "resolved_path_outside_root")
    await c.rpc("file.read", { path: "../private" }, "workspace_path_outside_root")
    await c.rpc("file.read", { path, cwd: temp }, "wrong_project")
    await c.rpc("file.read", { path: "binary" }, "binary_file")
    const large = await c.rpc("file.read", { path: "large" })
    assert.equal(large.truncated, true)
    await c.rpc("file.write", { path: "large", text: "cut", revision: large.revision }, "changed_on_disk")
    const saved = await c.rpc("file.write", { path, text: "💡\n", revision: first.revision })
    assert.ok(saved.revision.startsWith("3:"))
    await c.rpc("file.write", { path, text: "lost", revision: first.revision }, "changed_on_disk")
    assert.equal(readFileSync(join(root, path), "utf8"), "💡\n")
    console.log("ok   checkout, UTF-8 revision, stale save, symlink, binary and truncation")

    const term = { session: "one" }
    await c.rpc("terminal.open", term)
    await checkConcurrentSearch(c, term, user)
    await checkPendingProvider(c, term)
    await c.rpc("terminal.resize", { ...term, cols: 97, rows: 35 })
    await c.rpc("terminal.input", { ...term, data: "x=42; echo preserved-$x; tty\r" })
    await c.take(m => m.event === "terminal.output" && m.data.includes("preserved-42"))
    await c.close()
    c = client()
    assert.equal((await c.rpc("sessions.list")).terminals[0].session, term.session)
    assert.equal(runtime().pid, pid)
    await c.rpc("terminal.attach", term)
    await c.take(m => m.reset && m.data.includes("preserved-42"))
    // Five MiB of quotes produce ten MiB when JSON-escaped. Print them while
    // detached, then ensure the snapshot leaves the relay usable by other apps.
    writeFileSync(join(temp, "noise"), Buffer.alloc(5 * 1024 * 1024, 34))
    await c.rpc("terminal.input", { ...term, data:
        "while ! test -f ../start; do sleep .05; done; cat ../noise; echo tail-$x; touch ../done\r" })
    await c.rpc("terminal.detach", term)
    writeFileSync(join(temp, "start"), "")
    for (let i = 0; i < 500 && !existsSync(join(temp, "done")); i++) await delay(20)
    assert.ok(existsSync(join(temp, "done")))
    await c.rpc("terminal.attach", term)
    const snapshot = await c.take(m => m.reset && m.data.includes("tail-42"))
    assert.ok(Buffer.byteLength(snapshot.data) <= 1024 * 1024)
    assert.ok(snapshot.data.startsWith('"'.repeat(100000)))
    assert.equal((await c.rpc("file.read", { path })).revision, saved.revision)
    console.log("ok   reattached bounded PTY snapshot after 5 MiB output, same relay still reads files")
    await c.rpc("terminal.input", { ...term, data: "echo again-$x;exit\r" })
    await c.take(m => m.event === "terminal.output" && m.data.includes("again-42"))
    await c.take(m => m.event === "terminal.exit")
    await c.rpc("terminal.attach", term)
    await c.take(m => m.event === "terminal.exit")
    await c.rpc("terminal.open", { session: "two" })
    await c.rpc("terminal.close", { session: "two" })
    await c.take(m => m.event === "terminal.exit" && m.session === "two")
    await c.rpc("terminal.attach", { session: "two" })
    await c.take(m => m.event === "terminal.exit" && m.session === "two")
    assert.deepEqual((await c.rpc("sessions.list")).terminals, [])
    console.log("ok   live PTY, disconnect, history, resume, exit and explicit close")
    await checkTerminalReplies(c)
    await checkTerminalInterruption()

    const chat = { session: "fixture" }
    await c.rpc("chat.send", { ...chat, text: "Offline test" })
    const offer = await c.take(m => m.event === "agent.request")
    assert.equal(offer.tool, "browser.open")
    const reply = { ...chat, run: offer.run, requestId: offer.requestId, data: '{"ok":true,"result":{"target":101}}' }
    await c.rpc("agent.reply", { ...reply, run: "wrong" }, "stale_request")
    await c.rpc("agent.reply", reply)
    await c.rpc("agent.reply", reply, "stale_request")
    const approval = (await c.take(m => m.approvals?.length)).approvals[0]
    assert.match(approval.title, /echo fixture/)
    const answer = { ...chat, requestId: approval.requestId, allow: false }
    const reader = client(true)
    assert.deepEqual(await reader.take(m => m.event === "ready"), { event: "ready", workspace: root, readOnly: true })
    await checkSearch(reader, root)
    await reader.rpc("terminal.open", { session: "blocked" }, "read_only")
    await reader.rpc("terminal.attach", term, "read_only")
    await reader.rpc("chat.send", { ...chat, text: "blocked" }, "read_only")
    await reader.rpc("chat.stop", chat, "read_only")
    await reader.rpc("chat.approve", answer, "read_only")
    await reader.rpc("file.write", { path, text: "lost", revision: saved.revision }, "read_only")
    await reader.rpc("terminal.input", term, "read_only")
    await reader.rpc("terminal.input", { ...term, data: "\x1b[2;3R", reply: true }, "read_only")
    const streaming = { ...chat, chatDeltas: true }
    await reader.rpc("chat.attach", streaming)
    let transcript = await reader.take(m => m.event === "chat.state")
    assert.equal(transcript.sequence, 1)
    assert.deepEqual(transcript.approvals, [approval])
    const recovered = await reattachDuringRefresh(chat)
    await c.rpc("chat.approve", answer)
    await c.take(m => m.event === "agent.end" && m.run === offer.run)
    const legacy = await c.take(m => m.status === "idle" && m.messages.some(x => x.role === "assistant"))
    assert.equal(legacy.event, "chat.state")
    assert.equal(legacy.model, "stand-in")
    assert.equal(legacy.sequence, undefined)
    assert.deepEqual(await recovered.take(m => m.event === "chat.error" ||
        (m.status === "idle" && m.messages.some(x => x.role === "assistant"))), legacy)
    await recovered.close()
    console.log("ok   late failed chat refresh preserves the new snapshot and live updates")
    do {
        transcript = applyChatFrame(transcript, await reader.take(m => m.event === "chat.delta"))
    } while (transcript.status !== "idle" || !transcript.messages.some(x => x.role === "assistant"))
    assert.deepEqual(transcript, { ...legacy, sequence: transcript.sequence })
    await reader.rpc("chat.attach", streaming)
    const refreshed = await reader.take(m => m.event === "chat.state")
    assert.ok(refreshed.sequence > transcript.sequence)
    assert.deepEqual(refreshed.messages, transcript.messages)
    await c.close()
    await reader.rpc("chat.attach", chat)
    assert.deepEqual(await reader.take(m => m.event === "chat.state"), legacy)
    await reader.rpc("chat.detach", chat)
    // The provider may finish before the service commits its Git checkpoint.
    // Poll only this read, never repeat a submitted turn or approval.
    let diff = ""
    for (let i = 0; i < 50 && !diff; i++) {
        if (i) await delay(100)
        diff = (await reader.rpc("chat.diff", chat)).diff
    }
    assert.match(diff, /fixture-result/)
    assert.equal((await reader.rpc("file.read", { path: "result.txt" })).text, "fixture-result\n")
    await reader.close()
    console.log("ok   stand-in provider, authenticated MCP, stale response refusal, approval, headless diff")
    const rpc = await connect(root, true, () => {})
    await assert.rejects(rpc.call("projects.readFile", { cwd: home, relativePath: "userdata/secrets/bloodos-operator.json" }),
        { publicCode: "workspace_path_outside_root" })
    for (const [tag, args] of [
        ["projects.writeFile", { cwd: root, relativePath: path, contents: "blocked" }],
        ["terminal.write", { threadId: "fixture", terminalId: "one", data: "" }],
        ["orchestration.dispatchCommand", { type: "runtime-request.respond", commandId: "never", threadId: "fixture",
            requestId: approval.requestId, decision: "accept" }],
    ]) await assert.rejects(rpc.call(tag, args), { publicCode: "EnvironmentAuthorizationError" })
    console.log("ok   server scopes independently deny save, terminal write and approval")
    await checkIdle(client, bin, user, fixture)
}

try { await run() }
finally {
    for (const child of clients) child.kill()
    try {
        const { pid } = runtime()
        if (readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0").includes(home)) {
            process.kill(pid, "SIGTERM")
            for (let i = 0; i < 100; i++) {
                try { runtime() } catch { break }
                await delay(25)
            }
        }
    } catch (e) { if (e.code !== "ENOENT") throw e }
    rmSync(temp, { recursive: true, force: true })
}
