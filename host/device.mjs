import { randomBytes, randomUUID, timingSafeEqual } from "node:crypto"
import { once } from "node:events"
import { readFileSync, unlinkSync, writeFileSync } from "node:fs"
import { createServer } from "node:net"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { fault, sha } from "./service.mjs"
import { validTool } from "./tools.mjs"

const stale = () => fault("stale_request", "Device request is no longer active.")
const active = (t, messageId) => t.runs.find(run => run.userMessageId === messageId &&
    ["starting", "running", "waiting"].includes(run.status))

// A private, temporary offer in BloodCode's owner-only state. It is consulted
// only by the Codex launcher in codex.patch and consumed on first handshake.
function publish(path, secret, name) {
    const script = fileURLToPath(new URL("mcp.mjs", import.meta.url))
    const config = `mcp_servers.bloodos={command=${JSON.stringify(process.execPath)},` +
        `args=${JSON.stringify([script, name])},env_vars=["BLOODOS_DEVICE_KEY","BLOODOS_DEVICE_RUN"]}`
    const load = () => {
        try { return JSON.parse(readFileSync(path, "utf8")) } catch { return null }
    }
    const old = load()
    if (old && Number.isSafeInteger(old.pid) && old.pid > 1) {
        try { process.kill(old.pid, 0) }
        catch (e) { if (e.code === "ESRCH") unlinkSync(path) }
    }
    try {
        writeFileSync(path, JSON.stringify({ config, secret, pid: process.pid }), { flag: "wx", mode: 0o600 })
    } catch { throw fault("busy", "Another device has a pending turn in this chat.") }
    return () => { if (load()?.secret === secret) unlinkSync(path) }
}

export function devices(home, projection, emit) {
    const sessions = new Map()
    const stop = session => sessions.get(session)?.close()
    process.on("exit", () => { for (const entry of sessions.values()) entry.clear() })
    async function open(session, messageId) {
        stop(session)
        const secret = randomBytes(32).toString("hex")
        const name = randomBytes(24).toString("hex")
        const server = createServer()
        server.maxConnections = 4
        server.listen("\0bloodos-" + name)
        await once(server, "listening")
        let clear
        try { clear = publish(join(home, "userdata/secrets/device-" + sha(session) + ".json"), secret, name) }
        catch (error) { server.close(); throw error }
        const pending = new Map()
        const entry = { messageId, close, clear, reply }
        sessions.set(session, entry)
        const timeout = setTimeout(close, 60000)
        let client, run
        function close() {
            if (sessions.get(session) !== entry) return
            sessions.delete(session)
            clearTimeout(timeout)
            clear()
            if (server.listening) server.close()
            for (const key of pending.keys()) cancel(key)
            if (client) {
                emit({ event: "agent.end", session, run })
                client.destroy()
            }
        }
        function send(id, data) {
            client.write(JSON.stringify({ id, data }) + "\n")
        }
        function cancel(requestId) {
            const request = pending.get(requestId)
            if (!request) return
            clearTimeout(request.timer)
            pending.delete(requestId)
            emit({ event: "agent.cancel", session, run, requestId })
            if (!client.destroyed) send(request.id, { ok: false, error: "Request expired or cancelled." })
        }
        async function current() {
            const t = await projection(session)
            if (sessions.get(session) !== entry || active(t, messageId)?.id !== run) {
                close()
                throw stale()
            }
        }
        async function reply(r) {
            const item = pending.get(r.requestId)
            if (!item || run !== r.run || item.deadline <= Date.now()) throw stale()
            const data = JSON.parse(r.data)
            if (typeof data?.ok !== "boolean" || r.data.length > 512 * 1024) throw stale()
            await current()
            if (!pending.delete(r.requestId)) throw stale()
            clearTimeout(item.timer)
            send(item.id, data)
        }
        async function accept(socket, msg) {
            if (socket !== client) {
                const key = Buffer.from(typeof msg.secret === "string" ? msg.secret : "")
                if (client || key.length !== secret.length || !timingSafeEqual(Buffer.from(secret), key) ||
                    typeof msg.run !== "string") return socket.destroy()
                run = msg.run
                await current()
                if (client || socket.destroyed) return socket.destroy()
                client = socket
                client.setTimeout(0)
                clearTimeout(timeout)
                server.close()
                clear()
                return
            }
            if (msg.cancel !== undefined) {
                for (const [key, request] of pending) if (request.id === msg.cancel) cancel(key)
                return
            }
            const { id, name, args } = msg
            if (pending.size >= 8 || !validTool(name, args) ||
                !(Number.isSafeInteger(id) || typeof id === "string" && id.length <= 128))
                return send(id, { ok: false, error: "Invalid device request." })
            await current()
            const requestId = randomUUID()
            const deadline = Date.now() + 50000
            const timer = setTimeout(() => cancel(requestId), 50000)
            pending.set(requestId, { id, timer, deadline })
            emit({ event: "agent.request", session, run, requestId, deadline, tool: name.replace("_", "."),
                data: JSON.stringify(args) })
        }
        server.on("connection", socket => {
            socket.setTimeout(5000, () => socket.destroy())
            socket.on("error", () => socket.destroy())
            socket.on("close", () => { if (socket === client) close() })
            socket.setEncoding("utf8")
            let buffer = ""
            let drain = Promise.resolve()
            socket.on("data", chunk => {
                socket.pause()
                buffer += chunk
                if (buffer.length > 128 * 1024) return socket.destroy()
                drain = drain.then(async () => {
                    let i
                    while (!socket.destroyed && (i = buffer.indexOf("\n")) !== -1) {
                        const line = buffer.slice(0, i)
                        buffer = buffer.slice(i + 1)
                        await accept(socket, JSON.parse(line))
                    }
                    socket.resume()
                }).catch(() => socket.destroy())
            })
        })
    }
    return {
        open, stop,
        update(session, t) {
            const entry = sessions.get(session)
            if (entry && t.runs.some(run => run.userMessageId === entry.messageId) && !active(t, entry.messageId))
                stop(session)
        },
        reply(r) {
            const entry = sessions.get(r.session)
            if (!entry) throw stale()
            return entry.reply(r)
        },
    }
}
