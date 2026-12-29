// Run only through scripts/test-codex-local, in an empty namespace with
// a throwaway checkout. No credentials or external model are needed.
import assert from "node:assert/strict"
import { execFileSync, spawn } from "node:child_process"
import { once } from "node:events"
import { mkdirSync, readFileSync, readdirSync, readlinkSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
import { networkInterfaces } from "node:os"
import { createInterface } from "node:readline"
import { setTimeout as delay } from "node:timers/promises"
import { serviceHome } from "./host/service.mjs"

assert.match(process.argv[2], /^net:\[\d+\]$/)
assert.notEqual(readlinkSync("/proc/self/ns/net"), process.argv[2])
assert.deepEqual(Object.keys(networkInterfaces()), ["lo"])
assert.equal(process.cwd(), "/home/offline")
assert.deepEqual(readdirSync("."), [])
writeFileSync("/etc/passwd", `offline:x:${process.getuid()}:${process.getgid()}::/home/offline:/bin/bash\n`)
const root = "/home/offline/project"
mkdirSync(root)
const git = (...args) => execFileSync("git", ["-C", root, ...args])
git("init", "-q")
git("-c", "user.name=Check", "-c", "user.email=check@example.invalid", "commit", "-qm", "test", "--allow-empty")

const answers = ["First local answer.", "Second local answer."]
let count = 0, model = ""
const server = createServer(async (req, res) => {
    if (req.url !== "/v1/responses" || req.method !== "POST") {
        res.writeHead(404).end()
        return
    }
    const chunks = []
    for await (const chunk of req) chunks.push(chunk)
    const body = JSON.parse(Buffer.concat(chunks).toString())
    assert.equal(body.stream, true)
    assert.equal(req.headers.authorization, undefined)
    // Codex can send a deferred MCP namespace in the input or an inline tool list.
    assert.ok(JSON.stringify([body.tools, body.input]).includes("mcp__bloodos"), "Device tools missing")
    assert.ok(body.input.some(m => m.role === "user" && m.content?.some(c => c.text === "Offline prompt " + count)))
    if (count) {
        assert.equal(body.model, model)
        assert.ok(body.input.some(m => m.role === "assistant" && m.content?.some(c => c.text === answers[0])),
            "Second turn did not resume the provider thread")
    }
    model = body.model
    assert.ok(model)
    const text = answers[count++]
    assert.ok(text)
    res.writeHead(200, { "content-type": "text/event-stream" })
    const event = (type, data) => res.write(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`)
    const item = { id: "msg_" + count, type: "message", role: "assistant", content: [], status: "in_progress" }
    const response = { id: "resp_" + count, object: "response", model: body.model, status: "in_progress", output: [] }
    event("response.created", { response })
    event("response.output_item.added", { output_index: 0, item })
    const part = { type: "output_text", text: "", annotations: [] }
    event("response.content_part.added", { output_index: 0, content_index: 0, item_id: item.id, part })
    for (const delta of [text.slice(0, 6), text.slice(6)]) {
        event("response.output_text.delta", { output_index: 0, content_index: 0, item_id: item.id, delta })
        await delay(110)
    }
    part.text = text
    event("response.output_text.done", { output_index: 0, content_index: 0, item_id: item.id, text })
    event("response.content_part.done", { output_index: 0, content_index: 0, item_id: item.id, part })
    item.content.push(part)
    item.status = "completed"
    event("response.output_item.done", { output_index: 0, item })
    event("response.completed", { response: { ...response, output: [item], status: "completed" } })
    res.end()
})
server.listen(0, "127.0.0.1")
await once(server, "listening")
mkdirSync(".codex", { mode: 0o700 })
writeFileSync(".codex/config.toml", `
model_provider = "offline"
check_for_update_on_startup = false
[model_providers.offline]
name = "Offline fixture"
base_url = "http://127.0.0.1:${server.address().port}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
[projects."${root}"]
trust_level = "trusted"
`)
const state = serviceHome(root) + "/userdata"
mkdirSync(state, { recursive: true, mode: 0o700 })
writeFileSync(state + "/settings.json", JSON.stringify({ providers: {
    codex: { binaryPath: "/fixture/bin/codex" }, claudeAgent: { enabled: false },
} }))
console.log(execFileSync("/fixture/bin/codex", ["--version"], { encoding: "utf8" }).trim())
const child = spawn(process.execPath, ["/fixture/host/client.mjs", "--workspace", root], { stdio: ["pipe", "pipe", "inherit"] })
const channel = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
// Only inspect processes in the disposable PID namespace. Never log argv.
function providerProcesses() {
    const active = []
    for (const id of readdirSync("/proc").filter(name => /^\d+$/.test(name))) {
        let args
        try { args = readFileSync(`/proc/${id}/cmdline`, "utf8").split("\0") }
        catch (e) { if (e.code === "ENOENT") continue; throw e }
        if (args[1] === "app-server" || args[1] === "/fixture/host/mcp.mjs") active.push(id)
    }
    return active
}
async function next() {
    const { value, done } = await channel.next()
    assert.ok(!done, "BloodOS relay exited")
    const m = JSON.parse(value)
    assert.notEqual(m.event, "disconnected", m.error)
    assert.notEqual(m.ok, false, m.error)
    assert.notEqual(m.status, "failed")
    return m
}
try {
    assert.equal((await next()).event, "ready")
    const expected = []
    for (const i of [0, 1]) {
        child.stdin.write(JSON.stringify({ id: i + 1, op: "chat.send", text: "Offline prompt " + i, session: "fixture" }) + "\n")
        expected.push({ role: "user", text: "Offline prompt " + i }, { role: "assistant", text: answers[i] })
        let done = false, acknowledged = false, device = false
        while (!done || !acknowledged || !device) {
            const m = await next()
            if (m.id === i + 1 && m.ok) acknowledged = true
            // Only a successful private MCP handshake emits an end event.
            if (m.event === "agent.end" && m.session === "fixture") device = true
            if (m.status === "idle" && m.messages?.at(-1)?.text === answers[i]) {
                assert.deepEqual(m.messages, expected)
                assert.equal(m.model, model)
                done = true
            }
        }
        if (i === 0 && process.argv[3] === "--retire") {
            assert.ok(providerProcesses().length, "First provider already gone")
            for (let j = 0; j < 300 && providerProcesses().length; j++) await delay(100)
            assert.deepEqual(providerProcesses(), [], "Provider or MCP worker still running after the grace period")
            console.log("ok   idle Codex and MCP processes exited before the next prompt")
        }
    }
    assert.equal(count, 2)
    console.log("ok   real Codex handshake, device tool discovery, two local SSE turns and thread resume")
} finally {
    child.stdin.end()
    child.kill()
    server.close()
}
