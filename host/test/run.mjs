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

const project = fileURLToPath(new URL("../../", import.meta.url))
const out = resolve(process.env.BLOODOS_OUT || join(project, "out"))
const fork = resolve(process.env.BLOODCODE_SRC || join(project, "../bloodcode"))
const revision = readFileSync(join(out, "host/revision"), "utf8").trim()
const fixture = execFileSync("git", ["-C", fork, "show", revision + ":tools/platforms/stand-in.mjs"], { encoding: "utf8" })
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
function client(readOnly = false) {
    const child = spawn(process.execPath, [join(out, "host/client.mjs"), "--workspace", root, ...(readOnly ? ["--read-only"] : [])],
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

async function run() {
    symlinkSync(process.execPath, join(bin, "node"))
    copyFileSync(join(project, "host/test/provider.mjs"), join(bin, "provider.mjs"))
    const modified = fixture.replace('  tell("turn/started"', '  await interject(send, threadId, turnId, cwd);\n  tell("turn/started"')
        .replace('  const { id, method, params', '  respond(JSON.parse(line));\n  const { id, method, params')
    assert.match(modified, /await interject/)
    writeFileSync(join(bin, "fixture.mjs"), 'import { interject, respond } from "./provider.mjs"\n' + modified)
    for (const name of ["codex", "claude"]) {
        writeFileSync(join(bin, name), `#!/bin/sh\nexec node "$(dirname "$0")/fixture.mjs" ${name} "$@"\n`, { mode: 0o700 })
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
    let c = client()
    assert.equal((await c.take(m => m.event === "ready")).workspace, root)
    const pid = runtime().pid
    assert.equal(statSync(join(home, "userdata/secrets/bloodos-operator.json")).mode & 0o777, 0o600)
    assert.ok((await c.rpc("file.search", { query: "one" })).paths.includes(path))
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
    await reader.rpc("chat.approve", answer, "read_only")
    await reader.rpc("file.write", { path, text: "lost", revision: saved.revision }, "read_only")
    await reader.rpc("terminal.input", term, "read_only")
    await c.rpc("chat.approve", answer)
    await c.take(m => m.event === "agent.end" && m.run === offer.run)
    await c.take(m => m.status === "idle" && m.messages.some(x => x.role === "assistant"))
    await c.close()
    await reader.rpc("chat.attach", chat)
    await reader.take(m => m.status === "idle" && m.messages.some(x => x.role === "assistant"))
    await reader.rpc("chat.detach", chat)
    const { diff } = await reader.rpc("chat.diff", chat)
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
