import assert from "node:assert/strict"
import { copyFileSync, existsSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"

export async function checkIdle(client, bin, home, fixture) {
    const head = fixture.slice(0, fixture.indexOf("async function turn("))
    const tail = fixture.slice(fixture.indexOf("readline.createInterface"))
        .replace('on("close", () => process.exit(0))', 'on("close", close)')
    assert.match(tail, /on\("close", close\)/)
    copyFileSync(new URL("./idle-provider.mjs", import.meta.url), join(bin, "idle-provider.mjs"))
    writeFileSync(join(bin, "fixture.mjs"), head + 'import { configure } from "./idle-provider.mjs"\n' +
        'const { turn, close } = configure(answers, send)\n' + tail)
    const marker = key => join(home, key)
    const record = key => JSON.parse(readFileSync(marker(key), "utf8"))
    const wait = async (label, check) => {
        for (let i = 0; i < 650; i++) {
            if (check()) return
            await delay(50)
        }
        assert.fail("Timed out waiting for " + label)
    }
    const shell = client()
    await shell.take(m => m.event === "ready")
    const submit = async (mode, session = mode) => {
        writeFileSync(marker("idle-case"), mode)
        await shell.rpc("chat.send", { session, text: "prompt " + mode })
        if (session === "race" && mode !== session) writeFileSync(marker("release-race"), "")
        const result = await shell.take(m => m.session === session && m.event === "chat.state" &&
            m.messages.some(x => x.text === "answer " + mode) && m.status !== "running")
        assert.equal(result.status, mode === "failed" ? "failed" : "idle")
        return result.messages
    }
    const terminal = { session: "standby" }
    await shell.rpc("terminal.open", terminal)
    const excluded = ["command", "tool", "unknown", "child", "invalid", "question", "approval", "hidden", "malformed", "broken",
        "failed", "interrupted", "unsupported", "ephemeral", "late"]
    for (const mode of ["race", "normal", ...excluded]) await submit(mode)
    const settled = Date.now()
    await wait("provider stdin to close", () => existsSync(marker("race.end")))
    assert.ok(record("race.end") - record("race.start").time >= 19900, "provider retired too early")
    assert.ok(!existsSync(marker("release-race")))
    const resume = async session => {
        const mode = session + "-next"
        const rows = await submit(mode, session)
        const before = record(session + ".start"), after = record(mode + ".start")
        assert.notEqual(after.pid, before.pid)
        assert.equal(after.threadId, before.threadId)
        assert.deepEqual(rows.map(x => x.text), ["prompt " + session, "answer " + session,
            "prompt " + mode, "answer " + mode])
    }
    await resume("race")
    const plain = record("normal.start")
    await wait("graceful exit", () => existsSync(marker("normal.end")) && !existsSync("/proc/" + plain.pid))
    const reader = client(true)
    await reader.rpc("chat.attach", { session: "normal" })
    const history = await reader.take(m => m.event === "chat.state")
    assert.equal(history.status, "idle")
    assert.deepEqual(history.messages.map(m => m.text), ["prompt normal", "answer normal"])
    await reader.close()
    await resume("normal")
    await shell.rpc("terminal.input", { ...terminal, data: 'touch "$HOME/standby-live"\r' })
    await wait("PTY after chat retirement", () => existsSync(marker("standby-live")))
    await shell.rpc("terminal.close", terminal)
    await delay(Math.max(0, settled + 21000 - Date.now()))
    for (const mode of excluded) {
        assert.ok(!existsSync(marker(mode + ".end")), mode + " was retired")
        assert.ok(existsSync("/proc/" + record(mode + ".start").pid), mode + " exited")
    }
    await shell.close()
    console.log("ok   idle device retirement, racing send, graceful resume, live PTY and excluded activity")
}
