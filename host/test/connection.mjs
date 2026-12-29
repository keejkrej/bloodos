// A disposable SSH shim exercises the stdio relay without connecting to a
// real host, reading an SSH config, or using the user's key material.
import assert from "node:assert/strict"
import { execFileSync, spawnSync } from "node:child_process"
import { mkdirSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"

// Drop the WebSocket after authentication and before open, just as a service
// stopping during startup would. The private peer never receives a ticket.
export function checkInterruptedHandshake(out, temp, root) {
    const stub = join(temp, "dropped.mjs")
    writeFileSync(stub, `
import { createServer } from "node:net"
import { once } from "node:events"
const server = createServer(socket => { socket.destroy(); server.close() })
server.listen(0, "127.0.0.1")
await once(server, "listening")
globalThis.WebSocket = class extends WebSocket {
    constructor() { super("ws://127.0.0.1:" + server.address().port) }
}
`)
    const reply = spawnSync(process.execPath, ["--import", stub, join(out, "host/client.mjs"), "--workspace", root], {
        input: "", encoding: "utf8", timeout: 5000,
    })
    assert.ifError(reply.error)
    assert.equal(reply.status, 1, reply.stderr)
    assert.doesNotMatch(reply.stderr, /unsettled top-level await/)
    const failure = JSON.parse(reply.stdout)
    assert.equal(failure.event, "disconnected")
    assert.match(failure.error, /BloodCode.*connection/)
    console.log("ok   interrupted WebSocket handshake reports a connection error and exits promptly")
}

export function checkBridge(project, temp) {
    const stub = join(temp, "unresponsive.mjs")
    writeFileSync(stub, 'process.on("SIGTERM", () => {}); console.log("ready"); setTimeout(() => {}, 8000)\n')
    const binary = join(temp, "connection-test")
    execFileSync("cc", ["-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread", join(project, "host/test/connection.c"),
        join(project, "host/src/connection.c"), "-o", binary])
    execFileSync(binary, [], { env: { ...process.env, BLOODOS_CLIENT: stub }, timeout: 10000 })
    console.log("ok   oversized record refusal, bounded shutdown, no surviving child and clean restart")
}

export function checkRemote(out, temp) {
    const bin = join(temp, "relay-bin")
    mkdirSync(bin)
    writeFileSync(join(bin, "ssh"), `#!${process.execPath}
const { writeFileSync } = require("node:fs")
const { MODE, TRACE } = process.env
writeFileSync(TRACE, JSON.stringify(process.argv.slice(2)))
const emit = message => console.log(JSON.stringify(message))
if (MODE === "no-host") emit({ event: "disconnected", error: "Workspace directory is unavailable on the host." })
else if (MODE === "noise") console.log("hello from shell")
else if (MODE === "premature") emit({ event: "chat.state", session: "early" })
else {
    emit({ event: "agent.forward", remotePort: 100, localPort: 12345 })
    emit({ event: "ready", workspace: "/canonical", readOnly: MODE !== "downgrade" })
    if (MODE === "ok") {
        let body = ""
        process.stdin.on("data", data => body += data)
        process.stdin.on("end", () => {
            const request = JSON.parse(body)
            emit({ id: request.id, op: request.op, ok: true })
            emit({ event: "disconnected", error: "Remote service stopped." })
        })
    }
}
`, { mode: 0o700 })
    const trace = join(temp, "ssh-args")
    const run = mode => {
        const reply = spawnSync(process.execPath, [join(out, "host/client.mjs"), "--workspace", "/work with spaces"], {
            input: '{"id":7,"op":"sessions.list"}\n', encoding: "utf8", timeout: 5000,
            env: { PATH: bin, HOME: temp, MODE: mode, TRACE: trace, BLOODOS_SSH: "devbox", BLOODOS_READ_ONLY: "1",
                BLOODOS_FORWARD_PORT: "3000" },
        })
        assert.ifError(reply.error)
        assert.equal(reply.status, 1, reply.stderr)
        return reply.stdout.trim().split("\n").map(line => JSON.parse(line))
    }
    const replies = run("ok")
    assert.equal(replies.length, 5)
    assert.deepEqual(replies[0], { event: "ready", workspace: "/canonical", readOnly: true })
    assert.equal(replies[1].event, "agent.forward")
    assert.equal(replies[1].remotePort, 3000)
    assert.ok(replies[1].localPort > 0)
    assert.deepEqual(replies[2], { id: 7, op: "sessions.list", ok: true })
    assert.deepEqual(replies[3], { event: "agent.forward", localPort: 0, remotePort: 0 })
    assert.deepEqual(replies[4], { event: "disconnected", error: "Remote service stopped." })
    const args = JSON.parse(readFileSync(trace, "utf8"))
    for (const arg of ["-oConnectTimeout=12", "-oConnectionAttempts=1", "-oServerAliveInterval=15",
        "-oServerAliveCountMax=2", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oForwardAgent=no",
        "-oExitOnForwardFailure=yes", "--read-only", Buffer.from("/work with spaces").toString("base64url")])
        assert.ok(args.includes(arg), arg)
    for (const [mode, pattern] of [["no-host", /unavailable on the host/], ["noise", /Unexpected SSH output/],
        ["premature", /handshake/], ["downgrade", /handshake/]]) {
        const messages = run(mode)
        assert.equal(messages.length, 1)
        assert.equal(messages[0].event, "disconnected")
        assert.match(messages[0].error, pattern)
    }
    console.log("ok   SSH handshake, access downgrade refusal, verified forward, clean disconnect reason and time bounds")
}
