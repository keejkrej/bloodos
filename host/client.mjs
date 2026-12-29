#!/usr/bin/env node
// Each shell owns one of these relays. Exiting it drops subscriptions only.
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
        "-oStrictHostKeyChecking=yes", "-oBatchMode=yes", "-oForwardAgent=no", "-oForwardX11=no"]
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
    process.stdin.pipe(child.stdin)
    process.stdin.on("end", () => child.kill())
    child.on("error", () => fail(fault("ssh_missing", "Could not start SSH.")))
    let ready = false
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
    for await (const line of lines) {
        if (process.stdout.writableNeedDrain) await once(process.stdout, "drain")
        let msg
        try { msg = JSON.parse(line) }
        catch { throw fault("ssh_output", "Unexpected SSH output. Check the remote shell startup files.") }
        if (msg.event === "agent.forward") continue
        emit(msg)
        if (!ready && msg.event === "ready") {
            ready = true
            if (localPort) emit({ event: "agent.forward", localPort, remotePort })
        }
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
const allowedRead = new Set(["sessions.list", "file.read", "file.search", "chat.attach", "chat.detach", "chat.diff"])
const active = run => !["failed", "completed", "interrupted", "cancelled"].includes(run.status)
function chatState(session, t) {
    const messages = [], approvals = []
    let budget = 256 * 1024
    for (const item of t.turnItems.toReversed()) {
        if (item.type === "approval_request" && ["pending", "running", "waiting"].includes(item.status)) {
            approvals.push({ requestId: item.requestId,
                title: [item.requestKind, item.prompt || item.reason].filter(Boolean).join(" · ") || "Permission requested" })
        }
        if (!budget || messages.length >= 250) continue
        let role = "tool", body
        switch (item.type) {
            case "assistant_message": role = "assistant"; body = item.text; break
            case "user_message": role = "user"; body = item.text; break
            case "command_execution": body = [item.input, item.output].filter(Boolean).join("\n"); break
            case "file_change": body = [item.fileName, item.diffStr].filter(Boolean).join("\n"); break
            case "dynamic_tool": body = item.title || item.toolName; break
            case "error": body = item.failure?.message; break
            case "system_notice": body = item.message; break
            case "proposed_plan": body = item.markdown; break
        }
        if (!body) continue
        const part = body.slice(-Math.min(budget, role === "tool" ? 8192 : budget))
        messages.push({ role, text: part })
        budget -= part.length
    }
    const last = t.runs.reduce((a, b) => a && a.ordinal > b.ordinal ? a : b, null)
    const status = t.runs.some(active) ? "running" : last?.status === "failed" ? "failed" : "idle"
    return { event: "chat.state", session, status, messages: messages.reverse(), approvals }
}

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
    const { call, snapshot, subscribe } = await connect(root, readOnly, () => process.exit(1), process.stdout)
    const projectId = "bloodos-" + sha(root).slice(0, 24)
    if (!readOnly) await call("projects.mutate", {
        type: "project.create", commandId: projectId, projectId, workspaceRoot: root, title: basename(root) || "Workspace",
    })
    const terms = new Map(), chats = new Map()
    const projection = async threadId => {
        const t = await call("orchestration.getThreadProjection", { threadId })
        if (t.thread.projectId !== projectId || t.thread.worktreePath || t.thread.deletedAt)
            throw fault("wrong_project", "Chat does not belong to this checkout.")
        return t
    }
    const device = devices(serviceHome(root), projection, emit)
    const dispatch = (type, threadId, args) => call("orchestration.dispatchCommand", {
        type, threadId, commandId: randomUUID(), ...args,
    })
    const list = async () => {
        const { snapshot: shell } = await snapshot("orchestration.subscribeShell")
        return shell.threads.filter(t => t.projectId === projectId && !t.worktreePath && validSession(t.id))
    }
    function watch(session) {
        if (chats.has(session)) return
        let timer, busy = false, dirty = false
        const refresh = async () => {
            if (busy) { dirty = true; return }
            busy = true
            dirty = false
            try {
                const t = await projection(session)
                if (chats.get(session) === stop) {
                    device.update(session, t)
                    emit(chatState(session, t))
                }
            } catch (e) { lost(e) }
            finally {
                busy = false
                if (dirty && chats.get(session) === stop) schedule()
            }
        }
        const schedule = () => {
            if (!timer) timer = setTimeout(() => { timer = null; refresh() }, 60)
        }
        const lost = error => {
            if (chats.get(session) !== stop) return
            stop()
            emit({ event: "chat.error", session, error: error?.publicCode === "too_large" ?
                error.message : "Chat subscription ended. Reattach to refresh." })
        }
        const cancel = subscribe("orchestration.subscribeThread", { threadId: session }, schedule, lost)
        const stop = () => { clearTimeout(timer); cancel(); chats.delete(session); device.stop(session) }
        chats.set(session, stop)
    }
    async function model() {
        const instanceId = env.BLOODOS_PROVIDER || "codex"
        const { providers } = await call("server.refreshProviders")
        const provider = providers.find(p => p.instanceId === instanceId && p.enabled)
        if (!provider || provider.status !== "ready" || provider.auth?.status === "unauthenticated")
            throw fault("provider_unavailable", `Install and sign in to ${instanceId} on the workspace host.`)
        const models = provider.models.filter(m => !m.hidden)
        const model = env.BLOODOS_MODEL || (models.find(m => m.isDefault) || models[0])?.slug
        if (!model) throw fault("model_unavailable", "Set BLOODOS_MODEL to a model available on this host.")
        return { instanceId, model }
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
        if (!inside(root, actual) || inside(privateDir, actual))
            throw fault("resolved_path_outside_root", "File resolves outside the workspace or inside private state.")
        if (!info.isFile()) throw fault("path_not_file", "Choose a regular file.")
        return { cwd: root, relativePath: path }
    }
    async function handle(r) {
        const { session, op, path } = r
        if (["cwd", "workspace", "root"].some(key => r[key] != null && r[key] !== root))
            throw fault("wrong_project", "Request targets another checkout.")
        if (readOnly && !allowedRead.has(op)) throw fault("read_only", "This connection is read-only.")
        if (/^(chat|terminal)\./.test(op) && !validSession(session)) throw fault("invalid_session", "Invalid session ID.")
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
            case "file.search": {
                const { entries } = await call("projects.searchEntries", { cwd: root, query: text(r.query ?? ""), limit: 100 })
                return { paths: entries.filter(e => e.kind === "file" && !inside(privateDir, join(root, e.path))).map(e => e.path) }
            }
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
                const exit = () => { terms.get(session)?.(); emit({ event: "terminal.exit", session }) }
                // No cwd on resume. A missing or exited PTY must never launch a replacement shell.
                const cancel = subscribe("terminal.attach", { ...at, ...size, resume: true, maxHistoryBytes }, v => {
                    if (v.type === "exited" || v.type === "closed") return exit()
                    if (v.snapshot || v.data != null) emit({ event: "terminal.output", session,
                        data: v.snapshot?.history ?? v.data, reset: !!v.snapshot })
                    if (v.snapshot?.status === "exited") exit()
                }, exit)
                terms.set(session, () => { cancel(); terms.delete(session) })
                return
            }
            case "terminal.resize":
            case "terminal.input":
                if (!terms.has(session)) throw fault("detached", "Attach to this terminal first.")
                if (op === "terminal.resize") await call("terminal.resize", { ...at, ...size })
                else await call("terminal.write", { ...at, data: r.data })
                return
            case "terminal.close":
                await call("terminal.close", at)
                if (terms.has(session)) { terms.get(session)(); emit({ event: "terminal.exit", session }) }
                return
            case "terminal.detach":
                terms.get(session)?.()
                return
            case "chat.detach": chats.get(session)?.(); return
            case "chat.attach":
                emit(chatState(session, await projection(session)))
                watch(session)
                return
            case "chat.send": {
                if (!text(r.text).trim()) throw fault("empty_message", "Write a message first.")
                const row = (await list()).find(t => t.id === session)
                if (row?.activeRunId) throw fault("busy", "Stop or finish the current turn before sending another.")
                const modelSelection = row?.modelSelection || await model()
                const sender = { createdBy: "user", creationSource: "web", modelSelection }
                if (!row) await dispatch("thread.create", session, {
                    ...sender, projectId, title: r.text.trim().slice(0, 96), runtimeMode: "approval-required",
                    interactionMode: "default", branch: null, worktreePath: null,
                })
                watch(session)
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
            emit({ ...envelope, ok: true, ...await handle(request) })
        } catch (e) {
            emit({ ...envelope, ok: false, code: e.publicCode || "bad_request",
                error: e.publicCode ? e.message.slice(0, 2048) : "Invalid host request." })
        }
    }
    process.stdout.end(() => process.exit())
}

try {
    const [option, path] = process.argv.slice(2)
    if (option === "--remote-root") await serve(Buffer.from(path, "base64url").toString())
    else if (env.BLOODOS_SSH) await remote(env.BLOODOS_SSH, path)
    else await serve(path)
} catch (error) { fail(error) }
