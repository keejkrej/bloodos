// Test-only extension to BloodCode's offline provider fixture. Exercise a
// real stdio MCP worker and make the turn wait for an actual approval reply.
import { spawn } from "node:child_process"
import { writeFileSync } from "node:fs"
import { createInterface } from "node:readline"

let answer
export function respond(message) {
    if (message.id === 919) answer?.(message.result?.decision)
}
export async function interject(send, threadId, turnId, cwd) {
    const config = process.argv.find(arg => arg.startsWith("mcp_servers.bloodos="))
    const args = JSON.parse(config.match(/args=(\[.*?\])/)[1])
    const peer = spawn(process.execPath, args, { stdio: ["pipe", "pipe", "inherit"] })
    const output = createInterface({ input: peer.stdout })
    const ask = (id, method, params) => peer.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n")
    ask(1, "initialize", { protocolVersion: "2025-06-18", capabilities: {} })
    ask(2, "tools/list", {})
    ask(3, "tools/call", { name: "browser_open", arguments: { url: "https://example.invalid" } })
    for await (const line of output) {
        const { id, result } = JSON.parse(line)
        if (id === 2 && !result.tools.some(t => t.name === "browser_scroll")) throw Error("Tool missing")
        if (id === 3) {
            if (JSON.parse(result.content[0].text).result.target !== 101) throw Error("MCP reply lost")
            const decision = new Promise(done => { answer = done })
            send({ id: 919, method: "item/commandExecution/requestApproval", params: {
                itemId: "test-approval", threadId, turnId, cwd, command: "echo fixture",
            } })
            if (await decision !== "decline") throw Error("Expected approval refusal")
            // A fixture edit, independent of the declined command, for checkpoint diff tests.
            writeFileSync("result.txt", "fixture-result\n")
            return
        }
    }
    throw Error("MCP worker did not answer")
}
