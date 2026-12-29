// Codex launches this stdio MCP peer for exactly one provider run. The only
// transport out is the originating BloodOS connection's private Unix socket.
import { createConnection } from "node:net"
import { createInterface } from "node:readline"
import { tools, validTool } from "./tools.mjs"

const secret = process.env.BLOODOS_DEVICE_KEY
const run = process.env.BLOODOS_DEVICE_RUN
delete process.env.BLOODOS_DEVICE_KEY
delete process.env.BLOODOS_DEVICE_RUN
if (!secret || !run || !/^[a-f0-9]{48}$/.test(process.argv[2])) process.exit(1)
const peer = createConnection("\0bloodos-" + process.argv[2])
const send = message => peer.write(JSON.stringify(message) + "\n")
peer.on("connect", () => send({ secret, run }))
peer.on("error", () => process.exit(1))
peer.on("close", () => process.exit())
process.stdout.on("error", () => process.exit(1))

const pending = new Set()
function reply(id, result, error) {
    process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id, result, error }) + "\n")
}
function result(id, data) {
    reply(id, { content: [{ type: "text", text: JSON.stringify(data) }], isError: data.ok !== true })
}
createInterface({ input: peer }).on("line", line => {
    const { id, data } = JSON.parse(line)
    if (pending.delete(id)) result(id, data)
})
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })
lines.on("close", () => process.exit())
lines.on("line", line => {
    let message
    try { message = JSON.parse(line) }
    catch { return reply(null, undefined, { code: -32700, message: "Invalid JSON" }) }
    const { id, method, params } = message
    if (id === undefined) {
        if (method === "notifications/cancelled" && pending.delete(params?.requestId)) send({ cancel: params.requestId })
        return
    }
    if (method === "initialize") return reply(id, {
        protocolVersion: "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "bloodos", version: "1.0.0" },
    })
    if (method === "ping") return reply(id, {})
    if (method === "tools/list") return reply(id, { tools })
    if (method !== "tools/call") return reply(id, undefined, { code: -32601, message: "Unsupported method" })
    const args = params?.arguments === undefined ? {} : params.arguments
    if (!validTool(params?.name, args) || pending.has(id) || pending.size >= 8)
        return result(id, { ok: false, error: "Invalid or busy device tool" })
    pending.add(id)
    send({ id, name: params.name, args })
})
