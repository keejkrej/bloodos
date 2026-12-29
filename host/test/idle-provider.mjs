// Test-only additions to the pinned provider. Markers contain process IDs,
// synthetic thread IDs and timing only. Each turn uses a different process.
import { existsSync, readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"

export function configure(answers, send) {
    const home = process.env.HOME
    const mode = readFileSync(join(home, "idle-case"), "utf8")
    const mark = (what, data) => writeFileSync(join(home, mode + "." + what), JSON.stringify(data))
    const prefix = "idle-" + process.pid
    answers["thread/start"] = ({ cwd }) => ({ thread: { id: prefix, ephemeral: mode === "ephemeral", cwd }, cwd })
    answers["thread/resume"] = ({ threadId, cwd }) => ({ thread: { id: threadId, ephemeral: false, cwd }, cwd })
    const items = mode === "hidden" ? [{ type: "mcpToolCall", id: "in-ack" }] : []
    answers["turn/start"] = () => ({ turn: { id: prefix, status: "inProgress", items, error: null } })
    if (mode !== "unsupported") answers["thread/name/set"] = () => ({})

    function turn({ threadId }) {
        const tell = (method, params) => send({ method, params: { threadId, turnId: prefix, ...params } })
        const item = (type, extra = {}) => {
            const id = prefix + "-" + type
            tell("item/started", { item: { id, type, status: "inProgress" } })
            tell("item/completed", { item: { id, type, status: "completed", ...extra } })
        }
        mark("start", { threadId, pid: process.pid, time: Date.now() })
        tell("turn/started", { turn: { id: prefix, items: [], status: "inProgress", error: null } })
        if (mode === "command") item("commandExecution", { command: "echo fixture", exitCode: 0 })
        if (mode === "tool") item("mcpToolCall", { server: "fixture", tool: "offline" })
        if (mode === "unknown") item("unknownTool")
        if (mode === "child") tell("thread/name/updated", { threadId: prefix + "-child" })
        if (mode === "invalid") process.stdout.write(Buffer.from([0xff, 10]))
        if (mode === "malformed") send({ method: "warning", params: [] })
        if (mode === "question") item("agentMessage", { delivery: "async", questions: [{ title: "Allow?" }] })
        if (mode === "approval") send({ id: 880, method: "item/commandExecution/requestApproval",
            params: { threadId, turnId: prefix, itemId: prefix, command: "echo fixture" } })
        item("agentMessage", { text: "answer " + mode, status: mode === "broken" ? "failed" : "completed" })
        const status = mode === "failed" || mode === "interrupted" ? mode : "completed"
        tell("turn/completed", { turn: { id: prefix, items: [], status, error: null } })
        if (mode === "late") setTimeout(() => tell("thread/name/updated", { threadName: "late" }), 12000)
    }

    function close() {
        if (!process.env.BLOODOS_DEVICE_RUN) process.exit(0)
        mark("end", Date.now())
        // Hold one graceful exit open until a follow-up is queued.
        if (mode !== "race") process.exit(0)
        setInterval(() => { if (existsSync(join(home, "release-race"))) process.exit(0) }, 10)
    }
    return { turn, close }
}
