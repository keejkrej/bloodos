// BLOODOS_CLIENT wrapper around the built relay. Keep synthetic traffic only
// in the disposable test HOME. Count what the desktop actually receives.
import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { createInterface } from "node:readline"

const file = name => join(process.env.HOME, name)
const mark = name => writeFileSync(file(name), "")
const { history, chunks, added } = JSON.parse(readFileSync(file("stream.json")))
const seed = !existsSync(file("seeded"))
const send = process.stdout.write.bind(process.stdout)
const deliver = line => {
    appendFileSync(file("delivered"), line)
    return send(line)
}

createInterface({ input: process.stdin }).on("line", line => {
    const { op } = JSON.parse(line)
    if (op.startsWith("chat.") && op !== "chat.diff") appendFileSync(file("requests"), line + "\n")
    if (op.startsWith("file.") || op.startsWith("agent.")) appendFileSync(file("navigation"), op + "\n")
    if (op === "chat.approve" && !existsSync(file("denying"))) {
        writeFileSync(file("failure"), "Diff navigation attempted an approval decision")
        process.exit(1)
    }
})

let receipt, late, heldRead, seenHistory = false
process.stdout.write = line => {
    const frame = JSON.parse(line)
    if (frame.op === "chat.diff" && frame.ok) {
        frame.diff = existsSync(file("finished"))
            ? "diff --git a/greeting.txt b/greeting.txt\n--- a/greeting.txt\n+++ b/greeting.txt\n" +
              `@@ -1,3 +1,3 @@\n Hello\n-Hi\n+${added}\n Cheers\n`
            : ""
        mark("diff")
        return send(JSON.stringify(frame) + "\n")
    }
    if (frame.op === "file.read" && frame.ok && !existsSync(file("held-read"))) {
        heldRead = line
        mark("held-read")
        return true
    }
    // The newly selected terminal cannot accept input before its snapshot.
    if (heldRead && frame.event === "terminal.output" && frame.reset) {
        send(heldRead)
        heldRead = undefined
        mark("released-read")
    }
    if (!(frame.event || frame.op).startsWith("chat.")) return send(line)
    if (seed) {
        seenHistory ||= frame.messages?.at(-1)?.text === history
        if (seenHistory && frame.status === "idle") mark("seeded")
        return send(line)
    }
    if (frame.op === "chat.send" && frame.ok) {
        receipt = line
        mark("held-send")
        return true
    }
    if (frame.event === "chat.delta") {
        const i = chunks.indexOf(frame.append || frame.messages.at(-1)?.text)
        if (i >= 0) {
            // The provider waits for draft-ready before sending this chunk.
            if (i === 0 && receipt) {
                deliver(receipt)
                receipt = undefined
                mark("chat.send")
            }
            mark("projected-" + i)
            if (i === 1) deliver(line) // Duplicate a real append.
            if (i === chunks.length - 1) {
                late = line // The pending approval will expose the gap.
                return true
            }
        }
    }
    const accepted = deliver(line)
    if (frame.ok) mark(frame.op)
    if (late && frame.op === "chat.attach" && frame.ok) {
        deliver(late) // After both the full state and the reattach receipt.
        late = undefined
        mark("late")
    }
    if (frame.event === "chat.state" && !frame.sequence && frame.status === "idle") mark("finished")
    return accepted
}

await import("../../out/host/client.mjs")
