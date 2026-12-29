// Runs in the pinned offline provider process. All actions use its real MCP
// launch config. Marker files synchronize the human side of the Xvfb test.
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { existsSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { createInterface } from "node:readline"
import { setTimeout as delay } from "node:timers/promises"

const file = name => join(process.env.HOME, name)
const mark = (name, data = "ready") => writeFileSync(file(name), data)
async function wait(name) {
    for (let i = 0; i < 400; i++) {
        if (existsSync(file(name))) return
        await delay(50)
    }
    throw Error("Timed out waiting for " + name)
}

export async function exercise() {
    try {
        const config = process.argv.find(arg => arg.startsWith("mcp_servers.bloodos="))
        const args = JSON.parse(config.match(/args=(\[.*?\])/)[1])
        const peer = spawn(process.execPath, args, { stdio: ["pipe", "pipe", "inherit"] })
        const responses = createInterface({ input: peer.stdout })[Symbol.asyncIterator]()
        let sequence = 0
        async function rpc(method, params) {
            const id = ++sequence
            peer.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n")
            const message = JSON.parse((await responses.next()).value)
            assert.equal(message.id, id)
            return message.result
        }
        async function call(name, args, denied = false) {
            const result = await rpc("tools/call", { name, arguments: args })
            const data = JSON.parse(result.content[0].text)
            assert.equal(data.ok, !denied, name + " " + JSON.stringify(data))
            if (denied) assert.equal(data.error, "access_denied")
            return data.result
        }
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {} })
        mark("find-request")
        const editor = await call("computer_list", { path: "greeting.txt" })
        const observe = () => call("computer_observe", editor)
        for (const action of ["open", "fill", "next"]) {
            const { ref } = await observe()
            await call("computer_act", { ...editor, action, ref, ...(action === "fill" ? { text: "Bob" } : {}) })
        }
        assert.equal((await observe()).line, 3)
        mark("browser-request")
        const url = readFileSync(file("url"), "utf8")
        const { target, access } = await call("browser_open", { url })
        assert.equal(access, "control")
        mark("opened")
        await wait("draft")
        const ref = async role => (await call("browser_observe", { target })).controls.find(c => c.role === role).ref
        await call("browser_fill", { target, ref: await ref("textbox"), text: "Alice,10\nBob,20" })
        await call("browser_click", { target, ref: await ref("button") })
        const { text } = await call("browser_wait", { target, text: "2 rows ready" })
        assert.match(text, /2 rows ready/)
        mark("preview", text)
        await wait("revoked")
        await call("browser_observe", { target }, true)
        mark("denied")
        peer.stdin.end()
    } catch (e) {
        mark("failure", e.stack)
        throw e
    }
}
