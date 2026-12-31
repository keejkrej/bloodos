// Runs in the pinned offline provider process. All actions use its real MCP
// launch config. Marker files synchronize the human side of the Xvfb test.
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs"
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

let answer
export function respond(message) {
    if (answer && message.id === 919) {
        appendFileSync(file("decisions"), "d")
        answer(message.result?.decision)
    }
}

export async function exercise(send, tell, threadId, turnId, cwd) {
    try {
        if (existsSync(file("stream.json"))) {
            const { history, chunks, suffix } = JSON.parse(readFileSync(file("stream.json")))
            const seed = !existsSync(file("turns"))
            appendFileSync(file("turns"), "t")
            const turn = { id: turnId, items: [], status: "inProgress", error: null }
            const item = { type: "agentMessage", id: seed ? "history" : "reply", phase: "final_answer" }
            tell("turn/started", { turn })
            tell("item/started", { item: { ...item, text: "" } })
            const append = delta => tell("item/agentMessage/delta", { itemId: item.id, delta })
            if (seed) append(history)
            else {
                await wait("draft-ready")
                for (const [i, chunk] of chunks.entries()) {
                    append(chunk)
                    // Pace the actual projection, independent of relay coalescing.
                    await wait("projected-" + i)
                    if (i === chunks.length - 2) await wait("prefix-checked")
                }
                const decision = new Promise(done => { answer = done })
                send({ id: 919, method: "item/commandExecution/requestApproval", params: {
                    itemId: "stream-approval", threadId, turnId, cwd, command: "echo fixture",
                } })
                assert.equal(await decision, "decline")
                append(suffix)
            }
            const text = seed ? history : chunks.join("") + suffix
            tell("item/completed", { item: { ...item, text } })
            tell("turn/completed", { turn: { ...turn, status: "completed" } })
            return true
        }
        // A separate offline turn survives a lost SSH reply. Count actual
        // provider deliveries independently of attempts seen by the relay.
        if (existsSync(file("ssh-approval"))) {
            appendFileSync(file("turns"), "t")
            const turn = { id: turnId, items: [], status: "inProgress", error: null }
            tell("turn/started", { turn })
            const decision = new Promise(done => { answer = done })
            send({ id: 919, method: "item/commandExecution/requestApproval", params: {
                itemId: "ssh-approval", threadId, turnId, cwd, command: "echo fixture",
            } })
            assert.equal(await decision, "decline")
            // End this turn here, before the stand-in's usual shell command.
            const item = { type: "agentMessage", id: "denied", phase: "final_answer" }
            const text = "Approval declined. No command ran."
            tell("item/started", { item: { ...item, text: "" } })
            tell("item/agentMessage/delta", { itemId: item.id, delta: text })
            tell("item/completed", { item: { ...item, text } })
            tell("turn/completed", { turn: { ...turn, status: "completed" } })
            return true
        }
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
        async function call(name, args, denied = "") {
            const result = await rpc("tools/call", { name, arguments: args })
            const data = JSON.parse(result.content[0].text)
            assert.equal(data.ok, !denied, name)
            if (denied) assert.deepEqual(data, { ok: false, error: denied })
            return data.result
        }
        await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {} })
        if (existsSync(file("ssh-preview"))) {
            mark("request")
            const url = readFileSync(file("ssh-preview"), "utf8")
            const { target, access } = await call("browser_open", { url })
            assert.equal(access, "control")
            await call("browser_wait", { target, text: "On the devbox" })
            mark("verified")
            await wait("release")
            peer.stdin.end()
            return
        }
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
        await call("browser_observe", { target }, "access_denied")
        mark("denied")
        await wait("handoff")
        await call("browser_request_tab", { target }, "Invalid or busy device tool")
        mark("request-selection")
        await call("browser_request_tab", undefined, "denied")
        mark("selection-denied")
        await wait("retry")
        mark("request-again")
        const tab = await call("browser_request_tab", {})
        assert.notEqual(tab.target, target)
        assert.equal(tab.access, "control")
        const existing = { target: tab.target }
        async function checkDraft(count) {
            const controls = (await call("browser_observe", existing)).controls
            await call("browser_click", { ...existing, ref: controls.find(c => c.role === "button").ref })
            const text = "Draft verified " + count
            const ready = await call("browser_wait", { ...existing, text })
            assert.ok(ready.text.includes(text))
        }
        await checkDraft(1)
        mark("verified")
        await wait("paused")
        await call("browser_observe", existing, "paused")
        mark("pause-confirmed")
        await wait("resumed")
        await call("browser_observe", existing)
        mark("resume-confirmed")
        await wait("returned")
        await checkDraft(2)
        await call("browser_observe", { target }, "access_denied")
        mark("return-verified")
        await wait("end-handoff")
        await call("browser_observe", existing, "access_denied")
        mark("handoff-ended")
        peer.stdin.end()
    } catch (e) {
        mark("failure", e.stack)
        throw e
    }
}
