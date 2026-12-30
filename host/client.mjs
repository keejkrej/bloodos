#!/usr/bin/env node
// Each shell owns one of these relays. Exiting it drops subscriptions only.
import { active, chatState, chatStream, selectModel } from "./chat.mjs"
import { isSearch, search } from "./search.mjs"
import { devices } from "./device.mjs"
import { randomUUID } from "node:crypto"
import { spawn } from "node:child_process"
import { realpathSync, statSync } from "node:fs"
import { once } from "node:events"
import { createServer } from "node:net"
import { basename, isAbsolute, join, relative } from "node:path"
import { createInterface } from "node:readline"
import { connect, fault, serviceHome, sha } from "./service.mjs"

const env = process.env
const readOnly = env.BLOODOS_READ_ONLY === "1" || process.argv.includes("--read-only")
// Includes the newline in the C transport. A control byte can expand to six
// bytes in JSON, so keep PTY history below even that worst-case encoding.
const frameLimit = 8 * 1024 * 1024
const maxHistoryBytes = 1024 * 1024
const emit = message => {
    const line = JSON.stringify(message)
    if (Buffer.byteLength(line) >= frameLimit)
        throw fault("too_large", "This host reply exceeds the 8 MiB transport limit.")
    process.stdout.write(line + "\n")
}
const fail = error => {
    if (process.stdout.writableEnded) return
    const reason = error?.publicCode ? error.message : "Could not connect to the BloodCode workspace service."
    process.stdout.end(JSON.stringify({ event: "disconnected", error: reason }) + "\n", () => process.exit(1))
}
process.stdout.on("error", () => process.exit(1))
process.stdin.on("error", () => process.exit(1))

async function remote(target, path) {
    if (!/^[\w.][\w.@-]*$/.test(target) || !isAbsolute(path))
        throw fault("invalid_remote", "Use an SSH host alias and an absolute remote workspace path.")
    const remotePort = Number(env.BLOODOS_FORWARD_PORT || 0)
    const args = ["-T", "-S", "none", "-oControlMaster=no", "-oControlPersist=no",
        "-oStrictHostKeyChecking=yes", "-oBatchMode=yes", "-oForwardAgent=no", "-oForwardX11=no",
        "-oConnectTimeout=12", "-oConnectionAttempts=1", "-oServerAliveInterval=15", "-oServerAliveCountMax=2"]
    let localPort = 0
    if (env.BLOODOS_FORWARD_PORT) {
        if (!/^[1-9]\d{0,4}$/.test(env.BLOODOS_FORWARD_PORT) || remotePort > 65535)
            throw fault("invalid_port", "BLOODOS_FORWARD_PORT must be a remote TCP port from 1 to 65535.")
        // Pick a candidate. OpenSSH must acquire the actual bind before ready.
        const probe = createServer()
        probe.listen(0, "127.0.0.1")
        await once(probe, "listening")
        localPort = probe.address().port
        await new Promise(done => probe.close(done))
        args.push("-oExitOnForwardFailure=yes", "-L", `127.0.0.1:${localPort}:127.0.0.1:${remotePort}`)
    } else args.push("-oClearAllForwardings=yes")
    // Only fixed words and a base64url argument cross the remote shell.
    args.push("--", target, "exec node ~/.local/share/bloodos/host/client.mjs --remote-root",
        Buffer.from(path).toString("base64url"))
    if (readOnly) args.push("--read-only")
    const child = spawn("ssh", args, { stdio: ["pipe", "pipe", "inherit"] })
    process.on("exit", () => { if (child.exitCode == null) child.kill() })
    process.on("SIGTERM", () => process.exit())
    child.stdin.on("error", () => {})
    child.on("error", () => fail(fault("ssh_missing", "Could not start SSH.")))
    // ConnectTimeout covers SSH setup, but not a remote startup file or
    // service that never announces the checkout. Never forward a request
    // before the remote relay confirms its identity and effective access.
    const startup = setTimeout(() => {
        child.kill()
        fail(fault("ssh_timeout", "SSH setup timed out. Check the remote shell and BloodOS host."))
    }, 60_000)
    let ready = false
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
    for await (const line of lines) {
        if (process.stdout.writableNeedDrain) await once(process.stdout, "drain")
        let msg
        try { msg = JSON.parse(line) }
        catch { throw fault("ssh_output", "Unexpected SSH output. Check the remote shell startup files.") }
        if (!msg || typeof msg !== "object" || Array.isArray(msg))
            throw fault("ssh_output", "Unexpected SSH output. Check the remote shell startup files.")
        if (msg.event === "agent.forward") continue
        if (msg.event === "disconnected") {
            if (ready && localPort) emit({ event: "agent.forward", localPort: 0, remotePort: 0 })
            throw fault("ssh_ended", typeof msg.error === "string" && msg.error ? msg.error.slice(0, 2048) : "Remote workspace disconnected.")
        }
        if (!ready || msg.event === "ready") {
            if (ready || msg.event !== "ready" || typeof msg.workspace !== "string" || !isAbsolute(msg.workspace)
                || typeof msg.readOnly !== "boolean" || (readOnly && !msg.readOnly))
                throw fault("ssh_handshake", "Unexpected workspace handshake. Install the matching BloodOS host.")
            clearTimeout(startup)
            ready = true
            emit(msg)
            if (localPort) emit({ event: "agent.forward", localPort, remotePort })
            process.stdin.pipe(child.stdin)
        } else emit(msg)
    }
    if (ready && localPort) emit({ event: "agent.forward", localPort: 0, remotePort: 0 })
    throw fault("ssh_ended", ready ? "SSH connection ended." :
        "SSH failed. Check host verification, login, preview port and the remote BloodOS installation.")
}

const revision = text => text.length + ":" + sha(text)
const validSession = id => typeof id === "string" && /^[A-Za-z0-9._-]{1,128}$/.test(id)
const text = value => {
    if (typeof value !== "string" || value.includes("\0") || !value.isWellFormed())
        throw fault("invalid_text", "Expected valid UTF-8 text.")
    return value
}
const allowedRead = new Set(["sessions.list", "file.read", "file.search", "file.searchContents", "chat.attach", "chat.detach", "chat.diff"])

async function serve(workspace) {
    if (typeof WebSocket !== "function") throw fault("missing_runtime", "Install Node.js 22.4 or newer.")
    if (!workspace || !isAbsolute(workspace)) throw fault("invalid_workspace", "An absolute workspace path is required.")
    let root
    try {
        root = realpathSync(workspace)
        if (!statSync(root).isDirectory()) throw Error()
    } catch { throw fault("invalid_workspace", "Workspace directory is unavailable on the host.") }
    const privateDir = join(serviceHome(root), "..", "..")
    const inside = (base, target) => !/^\.\.(\/|$)/.test(relative(base, target))
    if (inside(privateDir, root)) throw fault("invalid_workspace", "Choose a workspace outside the BloodOS state directory.")
    const { call, snapshot, subscribe } = await connect(root, readOnly,
        () => fail(fault("service_ended", "BloodCode disconnected. Reconnect to refresh this workspace.")), process.stdout)
    const state = realpathSync(privateDir)
    if (inside(state, root)) throw fault("invalid_workspace", "Choose a workspace outside the BloodOS state directory.")
    const projectId = "bloodos-" + sha(root).slice(0, 24)
    if (!readOnly) await call("projects.mutate", {
        type: "project.create", commandId: projectId, projectId, workspaceRoot: root, title: basename(root) || "Workspace",
    })
    const terms = new Map(), chats = new Map()
    const checked = (threadId, t) => {
        if (t?.thread?.id !== threadId || t.thread.projectId !== projectId || t.thread.worktreePath || t.thread.deletedAt)
            throw fault("wrong_project", "Chat does not belong to this checkout.")
        return t
    }
    const projection = async threadId => checked(threadId, await call("orchestration.getThreadProjection", { threadId }))
    const threadWindow = threadId => ({ threadId, acceptBoundedSnapshot: true, acceptHistoryGap: true })
    const history = async threadId => {
        const { projection: t, snapshotSequence } = await snapshot("orchestration.subscribeThread", threadWindow(threadId))
        if (!Number.isSafeInteger(snapshotSequence)) throw fault("bad_snapshot", "Could not read the conversation snapshot.")
        return { t: checked(threadId, t), snapshotSequence }
    }
    const device = devices(serviceHome(root), projection, emit)
    const dispatch = (type, threadId, args) => call("orchestration.dispatchCommand", {
        type, threadId, commandId: randomUUID(), ...args,
    })
    const list = async () => {
        const { snapshot: shell } = await snapshot("orchestration.subscribeShell")
        return shell.threads.filter(t => t.projectId === projectId && !t.worktreePath && validSession(t.id))
    }
    function watch(session, incremental, initial) {
        const existing = chats.get(session)
        if (existing) {
            if (initial) existing.publish(initial, true, incremental)
            return
        }
        const stream = chatStream(emit, incremental)
        let timer, busy = false, dirty = false
        let newest = -1, generation = 0, state
        const publish = ({ t, snapshotSequence }, reset, enable) => {
            // A reattach can finish while an earlier refresh is in flight.
            if (snapshotSequence > newest) {
                newest = snapshotSequence
                device.update(session, t)
                state = chatState(session, t)
            } else if (!reset) return
            stream(state, reset, enable)
            if (reset) generation++
        }
        const refresh = async () => {
            if (busy) { dirty = true; return }
            busy = true
            dirty = false
            const started = generation
            let frame
            try {
                frame = await history(session)
                if (chats.get(session) === entry) publish(frame)
            } catch (e) {
                // A successful reattach supersedes an older read even if the
                // sequence was unchanged. Recheck once for updates during it.
                if (!frame && started !== generation) dirty = true
                else lost(e)
            } finally {
                busy = false
                if (dirty && chats.get(session) === entry) schedule()
            }
        }
        const schedule = () => {
            if (!timer) timer = setTimeout(() => { timer = null; refresh() }, 60)
        }
        const lost = error => {
            if (chats.get(session) !== entry) return
            stop()
            emit({ event: "chat.error", session, error: error?.publicCode === "too_large" ?
                error.message : "Chat subscription ended. Reattach to refresh." })
        }
        const cancel = subscribe("orchestration.subscribeThread", threadWindow(session), change => {
            if (change.kind !== "snapshot" || change.snapshotSequence > newest) schedule()
        }, lost)
        const stop = () => { clearTimeout(timer); cancel(); chats.delete(session); device.stop(session) }
        const entry = { publish, stop }
        chats.set(session, entry)
        if (initial) publish(initial, true)
    }
    // A provider can take seconds to answer. Share one probe across chats
    // while continuing to service file and terminal requests.
    const sending = new Map()
    let checking
    async function model() {
        checking ??= call("server.refreshProviders", { fresh: true }).finally(() => { checking = undefined })
        let snapshot
        try { snapshot = await checking }
        catch { throw fault("provider_unavailable", "Provider check failed. Verify the CLI on the workspace host.") }
        return selectModel(snapshot.providers, env.BLOODOS_PROVIDER || "codex", env.BLOODOS_MODEL)
    }
    function filePath(path) {
        if (!text(path) || isAbsolute(path) || path.split("/").includes(".."))
            throw fault("workspace_path_outside_root", "Expected a workspace-relative file path.")
        const named = join(root, path)
        let actual, info
        try {
            actual = realpathSync(named)
            info = statSync(actual)
        } catch { throw fault("missing_file", "Workspace file is unavailable.") }
        if (!inside(root, actual) || inside(state, actual))
            throw fault("resolved_path_outside_root", "File resolves outside the workspace or inside private state.")
        if (!info.isFile()) throw fault("path_not_file", "Choose a regular file.")
        return { cwd: root, relativePath: path }
    }
    function validate(r) {
        const { session, op } = r
        if (["cwd", "workspace", "root"].some(key => r[key] != null && r[key] !== root))
            throw fault("wrong_project", "Request targets another checkout.")
        if (readOnly && !allowedRead.has(op)) throw fault("read_only", "This connection is read-only.")
        if (/^(chat|terminal)\./.test(op) && !validSession(session)) throw fault("invalid_session", "Invalid session ID.")
    }
    async function handle(r) {
        const { session, op, path } = r
        const at = { terminalId: session, threadId: "bloodos-terminals" }
        const size = { cols: r.cols || 80, rows: r.rows || 24 }
        switch (op) {
            case "agent.reply": await device.reply(r); return
            case "sessions.list": {
                const chats = (await list()).map(t => ({ session: t.id, title: t.title }))
                const { terminals } = await snapshot("subscribeTerminalMetadata")
                return { chats, terminals: terminals.filter(t => t.threadId === at.threadId && t.cwd === root &&
                    t.status === "running").map(t => ({ session: t.terminalId })) }
            }
            case "file.search":
            case "file.searchContents":
                return search(call, root, state, op, text(r.query ?? ""))
            case "file.read": {
                const { contents, truncated } = await call("projects.readFile", filePath(path))
                return { path, text: contents, revision: truncated ? "" : revision(contents), truncated }
            }
            case "file.write": {
                const contents = text(r.text)
                if (Buffer.byteLength(contents) > 1048576) throw fault("too_large", "Text editor limit is 1 MiB.")
                const position = filePath(path)
                const current = await call("projects.readFile", position)
                if (current.truncated || revision(current.contents) !== r.revision)
                    throw fault("changed_on_disk", "File changed on disk. Reload before saving.")
                await call("projects.writeFile", { ...position, contents, ifRevisions: [r.revision] })
                return { path, revision: revision(contents) }
            }
            case "terminal.open":
            case "terminal.attach": {
                terms.get(session)?.()
                if (op === "terminal.open") await call("terminal.open", { ...at, ...size, cwd: root })
                const stream = r.id
                const stop = (event, error) => {
                    if (terms.get(session) !== stop) return
                    terms.delete(session)
                    cancel()
                    if (event) emit({ event, session, stream, error })
                }
                // The subscription can finish even when the shell is still running.
                const lost = () => stop("terminal.error", "Terminal connection interrupted. Retry to reattach.")
                // No cwd on resume. A missing or exited PTY must never launch a replacement shell.
                const cancel = subscribe("terminal.attach", { ...at, ...size, resume: true, maxHistoryBytes }, v => {
                    // A batch can still contain chunks after cancellation.
                    if (terms.get(session) !== stop) return
                    if (v.type === "exited" || v.type === "closed") return stop("terminal.exit")
                    // BloodCode emits these only when PTY startup failed. Unlike
                    // an RPC failure there is then no live process to reattach.
                    if (v.type === "error" || (v.snapshot?.status === "error" && v.snapshot.pid === null))
                        return stop("terminal.exit", "The host could not start the shell.")
                    if (v.snapshot && !["running", "exited"].includes(v.snapshot.status)) return lost()
                    if (v.snapshot || v.data != null) emit({ event: "terminal.output", session, stream,
                        data: v.snapshot?.history ?? v.data, reset: !!v.snapshot })
                    if (v.snapshot?.status === "exited") stop("terminal.exit")
                }, lost)
                terms.set(session, stop)
                return
            }
            case "terminal.resize":
            case "terminal.input":
                if (!terms.has(session)) throw fault("detached", "Attach to this terminal first.")
                // BloodCode elects one viewer to answer terminal queries. User input stays independent.
                if (op === "terminal.resize") await call("terminal.resize", { ...at, ...size })
                else await call("terminal.write", { ...at, data: r.data, reply: r.reply === true })
                return
            case "terminal.close":
                await call("terminal.close", at)
                terms.get(session)?.("terminal.exit")
                return
            case "terminal.detach":
                terms.get(session)?.()
                return
            case "chat.detach": chats.get(session)?.stop(); return
            case "chat.attach":
                watch(session, r.chatDeltas === true, await history(session))
                return
            case "chat.send": {
                if (!text(r.text).trim()) throw fault("empty_message", "Write a message first.")
                const pending = sending.get(session)
                const row = (await list()).find(t => t.id === session)
                if (row?.activeRunId) throw fault("busy", "Stop or finish the current turn before sending another.")
                const modelSelection = row?.modelSelection || await Promise.race([pending.cancel.promise, model()])
                if (!modelSelection || pending.cancelled)
                    throw fault("send_cancelled", "Stopped before sending. Your draft is unchanged.")
                pending.cancel = undefined
                const sender = { createdBy: "user", creationSource: "web", modelSelection }
                if (!row) await dispatch("thread.create", session, {
                    ...sender, projectId, title: r.text.trim().slice(0, 96), runtimeMode: "approval-required",
                    interactionMode: "default", branch: null, worktreePath: null,
                })
                watch(session, r.chatDeltas === true)
                const messageId = randomUUID()
                if (modelSelection.instanceId === "codex") await device.open(session, messageId)
                try {
                    await dispatch("message.dispatch", session, { ...sender, messageId, text: r.text,
                        attachments: [], dispatchMode: { type: "start_immediately" } })
                } catch (e) { device.stop(session); throw e }
                return
            }
            case "chat.stop": {
                device.stop(session)
                const run = (await projection(session)).runs.find(active)
                if (run) await dispatch("run.interrupt", session, { runId: run.id, holdQueue: true })
                return
            }
            case "chat.approve": {
                const { approvals } = chatState(session, await projection(session))
                if (!approvals.some(a => a.requestId === r.requestId) || typeof r.allow !== "boolean")
                    throw fault("stale_request", "This approval request is no longer pending.")
                await dispatch("runtime-request.respond", session, { requestId: r.requestId, decision: r.allow ? "accept" : "decline" })
                return
            }
            case "chat.diff": {
                const t = await projection(session)
                const toTurnCount = t.checkpoints.reduce((last, c) =>
                    c.status === "ready" ? Math.max(last, c.appRunOrdinal || 0) : last, 0)
                if (!toTurnCount) return { diff: "" }
                const { diff } = await call("orchestration.getFullThreadDiff", { threadId: session,
                    ignoreWhitespace: false, toTurnCount })
                return { diff }
            }
            default: throw fault("unknown_op", "Unknown host operation.")
        }
    }
    emit({ event: "ready", workspace: root, readOnly })
    const report = (envelope, e) => emit({ ...envelope, ok: false, code: e.publicCode || "bad_request",
        error: e.publicCode ? e.message.slice(0, 2048) : "Invalid host request." })
    let searching
    const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })
    for await (const line of lines) {
        if (process.stdout.writableNeedDrain) await once(process.stdout, "drain")
        let envelope = {}
        try {
            const request = JSON.parse(line)
            const { id, op, session } = request
            if (!(id == null || Number.isSafeInteger(id) || typeof id === "string" && id.length <= 128) ||
                typeof op !== "string" || op.length > 128 ||
                session != null && (typeof session !== "string" || session.length > 128))
                throw fault("bad_request", "Invalid request envelope.")
            envelope = { id, op, session }
            validate(request)
            const reply = async () => emit({ ...envelope, ok: true, ...await handle(request) })
            if (isSearch(op)) {
                if (searching) throw fault("search_busy", "A workspace search is already running.")
                searching = reply().catch(e => report(envelope, e)).finally(() => { searching = undefined })
            } else if (op === "chat.send" || (op.startsWith("chat.") && sending.has(session))) {
                // Queue this chat's reads behind its send, not on the input
                // loop. Stop can still cancel a blocked provider check.
                let pending = sending.get(session)
                if (op === "chat.send") {
                    if (pending || sending.size >= 8)
                        throw fault("busy", "Wait for pending chats before sending another prompt.")
                    pending = { cancel: Promise.withResolvers(), done: Promise.resolve(), count: 0 }
                    sending.set(session, pending)
                }
                const cancel = op === "chat.stop" && pending.cancel
                // Reserve one slot for Stop even when reads fill the queue.
                if (pending.count >= (op === "chat.stop" ? 16 : 15))
                    throw fault("busy", "Too many pending requests for this chat.")
                if (cancel) {
                    pending.cancelled = true
                    cancel.resolve()
                }
                pending.count++
                const run = cancel ? () => emit({ ...envelope, ok: true }) : reply
                pending.done = pending.done.then(run).catch(e => report(envelope, e)).finally(() => {
                    if (--pending.count === 0) sending.delete(session)
                })
            } else await reply()
        } catch (e) { report(envelope, e) }
    }
    for (const pending of sending.values()) {
        pending.cancelled = true
        pending.cancel?.resolve()
    }
    await Promise.all([searching, ...Array.from(sending.values(), job => job.done)])
    process.stdout.end(() => process.exit())
}

try {
    const [option, path] = process.argv.slice(2)
    if (option === "--remote-root") await serve(Buffer.from(path, "base64url").toString())
    else if (env.BLOODOS_SSH) await remote(env.BLOODOS_SSH, path)
    else await serve(path)
} catch (error) { fail(error) }
