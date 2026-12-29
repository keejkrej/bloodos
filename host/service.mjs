// The service and its credentials stay on the workspace machine.
import { createHash, randomUUID } from "node:crypto"
import { spawn, execFileSync } from "node:child_process"
import { once } from "node:events"
import { mkdirSync, readFileSync, realpathSync, renameSync, statSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { basename, join, resolve } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"

export const sha = value => createHash("sha256").update(value).digest("hex")
export const fault = (code, message) => Object.assign(new Error(message), { publicCode: code })
export const serviceHome = root => resolve(process.env.BLOODOS_HOME || join(homedir(), ".local/state/bloodos"),
    "workspaces", sha(root))

function load(path) {
    try { return JSON.parse(readFileSync(path, "utf8")) } catch { return null }
}

function live(home, binary) {
    const record = load(join(home, "userdata/server-runtime.json"))
    if (!record || !Number.isSafeInteger(record.pid) || record.pid <= 1) return
    const { pid, origin, port } = record
    if (!Number.isInteger(port) || port <= 0 || origin !== `http://127.0.0.1:${port}`) return
    // A stale PID might have been recycled. Never send a bearer to an arbitrary URL.
    try {
        const argv = readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0")
        if (basename(argv[0]) === basename(binary) && argv[1] === "serve" &&
            argv.includes("--base-dir") && argv[argv.indexOf("--base-dir") + 1] === home) return record
    } catch {}
}

async function start(root, home, binary, env) {
    const running = live(home, binary)
    if (running) return running
    // BloodCode takes a single-owner lock on this home, including on concurrent starts.
    const child = spawn(binary, ["serve", "--host", "127.0.0.1", "--port", "0", "--base-dir", home],
        { env, cwd: root, detached: true, stdio: "ignore" })
    await once(child, "spawn")
    child.unref()
    for (let i = 0; i < 160; i++) {
        await delay(50)
        const record = live(home, binary)
        if (record) return record
    }
    throw fault("start_failed", "BloodCode did not start. Check the workspace service and SQLite installation.")
}

async function signIn(origin, home, binary, env, readOnly) {
    const path = join(home, "userdata/secrets", readOnly ? "bloodos-reader.json" : "bloodos-operator.json")
    const scopes = ["orchestration:read", "filesystem:read", "terminal:read"]
    if (!readOnly) scopes.push("orchestration:operate", "terminal:operate", "filesystem:write")
    for (let cached = 1; cached >= 0; cached--) {
        let token = cached && load(path)?.token
        if (!token && cached) continue
        if (!token) {
            const args = ["auth", "session", "issue", "--base-dir", home, "--json",
                ...scopes.flatMap(scope => ["--scope", scope])]
            try {
                token = JSON.parse(execFileSync(binary, args, { env, encoding: "utf8", timeout: 10000,
                    stdio: ["ignore", "pipe", "ignore"] })).token
            } catch { throw fault("auth_failed", "BloodCode could not issue a workspace session.") }
            if (!token) break
            const tmp = path + "." + randomUUID()
            writeFileSync(tmp, JSON.stringify({ token }), { mode: 0o600, flag: "wx" })
            renameSync(tmp, path)
        }
        const reply = await fetch(origin + "/api/auth/websocket-ticket/rpc", {
            method: "POST", redirect: "error", signal: AbortSignal.timeout(6000),
            headers: { authorization: "Bearer " + token },
        })
        if (reply.ok) return (await reply.json()).ticket
        if (reply.status !== 401) break
    }
    throw fault("auth_failed", "BloodCode refused the workspace session.")
}

export async function connect(root, readOnly, disconnected, output) {
    const home = serviceHome(root)
    mkdirSync(home, { recursive: true, mode: 0o700 })
    const st = statSync(home)
    if (realpathSync(home) !== home || st.uid !== process.getuid() || (st.mode & 0o077))
        throw fault("unsafe_state", "BloodOS requires a private state directory.")
    let binary
    try { binary = realpathSync(process.env.BLOODOS_SERVER || fileURLToPath(new URL("../bloodcode", import.meta.url))) }
    catch { throw fault("missing_server", "BloodCode is missing. Build and install the matching BloodOS host.") }
    const keep = ["PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "TMPDIR", "CODEX_HOME",
        "CLAUDE_CONFIG_DIR", "SSH_AUTH_SOCK", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"]
    const env = { ...Object.fromEntries(keep.filter(k => process.env[k]).map(k => [k, process.env[k]])),
        T3CODE_HOME: home, TERM: "xterm-256color", DO_NOT_TRACK: "1", T3CODE_TELEMETRY_ENABLED: "false" }
    const { origin } = await start(root, home, binary, env)
    const ticket = await signIn(origin, home, binary, env, readOnly)
    const socket = new WebSocket(origin.replace("http:", "ws:") +
        "/ws?orchestrationProtocol=2&wsTicket=" + encodeURIComponent(ticket))
    // WebSocket is an EventTarget. Waiting only for "open" misses a failed
    // handshake, and AbortSignal.timeout alone does not keep Node alive.
    await new Promise((resolve, reject) => {
        const finish = reason => {
            clearTimeout(timer)
            socket.onopen = socket.onerror = null
            socket.onclose = reason ? null : disconnected
            if (reason) reject(fault("service_unavailable", reason))
            else resolve()
        }
        const timer = setTimeout(() => {
            finish("BloodCode connection timed out. Check the workspace service.")
            socket.close()
        }, 8000)
        socket.onopen = () => finish()
        socket.onerror = socket.onclose = () => finish("BloodCode connection failed during startup. Reconnect to refresh this workspace.")
    })
    const pending = new Map()
    let sequence = 0
    const send = frame => socket.send(JSON.stringify(frame))
    const deferred = []
    // BloodCode bounds in-flight stream chunks until the relay acknowledges
    // them. Let that window protect the queue when the shell is slow to read.
    const flush = () => {
        for (const ack of deferred.splice(0)) if (socket.readyState === WebSocket.OPEN) send(ack)
    }
    socket.onmessage = ({ data }) => {
        for (const msg of [JSON.parse(data)].flat()) {
            const id = msg.requestId
            const rpc = pending.get(id)
            if (msg._tag === "Chunk") {
                if (rpc) for (const value of msg.values) rpc.chunk(value)
                const ack = { _tag: "Ack", requestId: id }
                if (!output?.writableNeedDrain) send(ack)
                else {
                    if (!deferred.length) output.once("drain", flush)
                    deferred.push(ack)
                }
            } else if (rpc && msg._tag === "Exit") {
                pending.delete(id)
                clearTimeout(rpc.timer)
                if (msg.exit._tag === "Success") rpc.done(msg.exit.value)
                else {
                    const error = msg.exit.cause?.[0]?.error
                    rpc.reject(fault(error?.failure || error?._tag || "rpc_error",
                        error?.cause?.message || error?.message || `BloodCode refused ${rpc.tag}.`))
                }
            }
        }
    }
    function request(tag, payload, chunk, done, reject, timed) {
        const id = String(++sequence)
        const cancel = () => {
            if (pending.delete(id)) send({ _tag: "Interrupt", requestId: id })
        }
        const timer = timed && setTimeout(() => {
            cancel()
            reject(fault("timeout", `No reply from ${tag}. Check state before retrying.`))
        }, 30000)
        pending.set(id, { tag, chunk, done, reject, timer })
        send({ _tag: "Request", id, tag, payload, headers: [] })
        return () => { clearTimeout(timer); cancel() }
    }
    const call = (tag, payload = {}) => new Promise((done, reject) =>
        request(tag, payload, () => {}, done, reject, true))
    const snapshot = (tag, payload = {}) => new Promise((done, reject) => {
        const cancel = request(tag, payload, value => { cancel(); done(value) },
            () => reject(fault("stream_ended", "No snapshot available.")), reject, true)
    })
    const subscribe = (tag, payload, chunk, end) => request(tag, payload, chunk, end, end, false)
    return { call, snapshot, subscribe }
}
