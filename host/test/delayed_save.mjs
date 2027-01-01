// Hold the first real save receipt on the private recovery test connection.
import { appendFileSync, existsSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { createInterface } from "node:readline"

if (process.env.BLOODOS_MODEL !== "stand-in" || process.env.BLOODOS_SSH)
    throw Error("Run only with the local offline desktop fixture")

const held = join(process.env.HOME, "held-save")
const writes = join(process.env.HOME, "save-attempts")
createInterface({ input: process.stdin }).on("line", line => {
    if (JSON.parse(line).op === "file.write") appendFileSync(writes, "w")
})

const send = process.stdout.write.bind(process.stdout)
process.stdout.write = line => {
    const frame = JSON.parse(line)
    if (frame.op !== "file.write" || !frame.ok) return send(line)
    process.stdout.write = send
    writeFileSync(held, frame.revision)
    const deadline = Date.now() + 30000
    const timer = setInterval(() => {
        if (Date.now() > deadline) throw Error("Timed out waiting to release save receipt")
        if (existsSync(held)) return
        clearInterval(timer)
        send(line)
    }, 25)
    return true
}

await import("../../out/host/client.mjs")
