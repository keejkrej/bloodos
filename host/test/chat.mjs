import assert from "node:assert/strict"
import { chatState, chatStream, selectModel } from "../chat.mjs"

// Independent consumer with the same byte units as the native client.
export function applyChatFrame(previous, frame) {
    if (frame.event === "chat.state") return structuredClone(frame)
    assert.equal(frame.event, "chat.delta")
    assert.equal(frame.session, previous.session)
    assert.equal(frame.sequence, previous.sequence + 1)
    const { session, sequence, status, model, approvals, skip, keep, trimBytes, append } = frame
    const messages = structuredClone(previous.messages.slice(skip, skip + keep))
    if (trimBytes) messages[0].text = Buffer.from(messages[0].text).subarray(trimBytes).toString()
    if (append) messages.at(-1).text += append
    messages.push(...structuredClone(frame.messages))
    return { event: "chat.state", session, status, model, approvals, messages, sequence }
}

const user = text => ({ type: "user_message", text })
const assistant = text => ({ type: "assistant_message", text })
const command = output => ({ type: "command_execution", input: "$ test", output })
const running = [{ status: "running", ordinal: 1 }]
const approval = { type: "approval_request", requestId: "ok", status: "pending", prompt: "Run tests?" }

export function checkChatStream() {
    const provider = { instanceId: "codex", driver: "codex", enabled: true, installed: true, status: "ready",
        auth: { status: "authenticated", email: "private@example.invalid" }, models: [{ slug: "default-model" }] }
    const select = (changes, choice) => selectModel([{ ...provider, ...changes }], "codex", choice)
    assert.equal(select({}).model, "default-model")
    assert.equal(select({}, "custom").model, "custom")
    assert.throws(() => select({ enabled: false }), /Enable/)
    assert.throws(() => select({ installed: false, status: "error" }), /Install codex/)
    assert.throws(() => select({ installed: false, status: "error", message: "private --version" }), /Check codex --version/)
    assert.throws(() => select({ status: "error" }), /app-server/)
    assert.throws(() => select({ auth: { status: "unauthenticated" } }), /codex login/)
    assert.throws(() => select({ models: [] }), /BLOODOS_MODEL/)
    assert.throws(() => select({}, "  "), /BLOODOS_MODEL/)
    assert.match(chatState("s", { turnItems: [{ type: "error", failure: { message: "model_not_found" } }], runs: [] })
        .messages[0].text, /BLOODOS_MODEL/)
    let received, latest, count = 0
    const publish = chatStream(frame => {
        received = applyChatFrame(received, JSON.parse(JSON.stringify(frame)))
        latest = frame
        ++count
    }, true)
    function check(turnItems, runs = running, reset = false) {
        const state = chatState("session", { turnItems, runs })
        publish(state, reset)
        assert.deepEqual(received, { ...state, sequence: count })
        assert.ok(received.messages.length <= 250)
        let length = 0
        for (const row of received.messages) {
            assert.ok(row.text.isWellFormed())
            if (row.role === "tool") assert.ok(row.text.length <= 8192)
            length += row.text.length
        }
        assert.ok(length <= 256 * 1024)
    }

    check([])
    check([])
    assert.equal(count, 1)
    const prompt = user("Tests for café and 猫?")
    check([prompt, approval])
    check([prompt, assistant("Trying 💡")])
    check([prompt, assistant("Trying 💡…"), command("ok\n")])
    assert.equal(latest.append, "…")
    assert.deepEqual(latest.messages, [{ role: "tool", text: "$ test\nok\n" }])
    check([prompt, assistant("Rewrite"), command("ok\n🍎")])
    check([prompt, assistant("Rewrite"), command("ok\n🍎")], [])
    assert.equal(latest.keep, 3)
    assert.equal(latest.status, "idle")
    check([prompt, assistant("Rewrite")], [])
    check([prompt], [])
    check([], [])
    const long = "🍎".repeat(131072)
    check([assistant(long)])
    check([assistant(long + "✓")])
    assert.equal(latest.trimBytes, 4)
    assert.equal(latest.append, "✓")
    check([command(long)])
    check([command(long + "猫")])
    assert.equal(latest.trimBytes, 4)
    assert.equal(latest.append, "猫")
    const rows = Array.from({ length: 250 }, (_, i) => assistant("row " + i))
    check(rows)
    check([...rows, assistant("more")])
    assert.equal(latest.skip, 1)
    assert.equal(latest.keep, 249)
    check(rows, running, true)
    assert.equal(latest.event, "chat.state")
    const legacy = chatState("session", { turnItems: [prompt], runs: [] })
    publish(legacy, true, false)
    assert.deepEqual(received, legacy)
    publish(legacy, true, true)
    assert.equal(latest.event, "chat.state")
    console.log("ok   chat append, clipped Unicode, row eviction, rewrites, tools, approvals, forced base and legacy downgrade")
}

// Measure only projection, encoding and serialization on the relay. The
// service, transport, UI and any network costs are outside this comparison.
export function measureChatStream() {
    const history = Array.from({ length: 99 }, (_, i) =>
        (i % 10 ? assistant : user)(`Turn ${i} — ` + "Parsing a project and running tests. ".repeat(42)))
    const updates = Array.from({ length: 301 }, (_, i) => ({
        turnItems: [...history, assistant("Testing café, 猫, 💡 and text.\n".repeat(i + 1))], runs: running,
    }))
    function run(incremental, limit) {
        let bytes = 0
        const publish = chatStream(frame => { bytes += Buffer.byteLength(JSON.stringify(frame)) + 1 }, incremental)
        const start = process.cpuUsage()
        for (let i = 0; i < limit; ++i) publish(chatState("session", updates[i]))
        const { user, system } = process.cpuUsage(start)
        return { bytes, cpuMs: Math.round((user + system) / 1000) }
    }
    run(false, 20)
    run(true, 20)
    const full = run(false, updates.length), delta = run(true, updates.length)
    assert.ok(delta.bytes < full.bytes / 10)
    console.log("ok   relay encode, 100 messages and 300 appends", { full, delta })
}
