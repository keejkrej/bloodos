// Bounded presentation for the device. Provider history remains on the host.
import { fault } from "./service.mjs"

// Provider snapshots can include account details, paths and backend errors.
// Only send the device a setup step and the selected model slug.
export function selectModel(providers, instanceId, override) {
    const p = providers.find(p => p.instanceId === instanceId)
    const unavailable = reason => fault("provider_unavailable", reason)
    if (!p) throw unavailable("Check BLOODOS_PROVIDER on the workspace host. No matching provider.")
    if (!p.enabled) throw unavailable("Enable the selected provider in BloodCode on the workspace host.")
    const codex = p.driver === "codex"
    const cli = codex ? "codex" : "claude"
    if (p.auth?.status === "unauthenticated")
        throw unavailable(codex ? "Run codex login on the workspace host, then resend." :
            "Sign in to Claude on the workspace host, then resend.")
    if (p.status === "warning") throw unavailable("Provider check in progress. Try again shortly.")
    if (p.installed === false && !p.message?.includes("--version"))
        throw unavailable(`Install ${cli} on the workspace host or check its PATH.`)
    if (p.status !== "ready")
        throw unavailable(`Check ${cli} ${p.installed && codex ? "app-server" : "--version"} on the workspace host.`)
    const models = p.models.filter(m => !m.hidden && m.slug)
    // Private endpoints can accept custom identifiers absent from model/list.
    const model = override || (models.find(m => m.isDefault) || models[0])?.slug
    if (!model || !model.trim() || /[\u0000-\u001f\u007f]/.test(model))
        throw fault("model_unavailable", "Set BLOODOS_MODEL to a valid model on the workspace host.")
    return { instanceId, model }
}

export const active = run => !["failed", "completed", "interrupted", "cancelled"].includes(run.status)

// Local UTF-16 offsets are used solely to recognize a clipped first row.
// The device receives only row counts, UTF-8 byte lengths and complete text.
const clipped = new WeakMap()

export function chatState(session, t) {
    const messages = [], approvals = []
    let budget = 256 * 1024
    for (const item of t.turnItems.toReversed()) {
        if (item.type === "approval_request" && ["pending", "running", "waiting"].includes(item.status)) {
            approvals.push({ requestId: item.requestId,
                title: [item.requestKind, item.prompt || item.reason].filter(Boolean).join(" · ") || "Permission requested" })
        }
        if (!budget || messages.length >= 250) continue
        let role = "tool", body
        switch (item.type) {
            case "assistant_message": role = "assistant"; body = item.text; break
            case "user_message": role = "user"; body = item.text; break
            case "command_execution": body = [item.input, item.output].filter(Boolean).join("\n"); break
            case "file_change": body = [item.fileName, item.diffStr].filter(Boolean).join("\n"); break
            case "dynamic_tool": body = item.title || item.toolName; break
            case "error":
                body = item.failure?.message
                if (typeof body === "string" && /model[_ ]not[_ ]found|unknown model|model .{0,100}(?:not (?:available|supported)|does not exist)/i.test(body))
                    body = "Model unavailable. Check BLOODOS_MODEL on the workspace host and open a new chat."
                break
            case "system_notice": body = item.message; break
            case "proposed_plan": body = item.markdown; break
        }
        if (typeof body !== "string" || !body) continue
        let start = Math.max(0, body.length - Math.min(budget, role === "tool" ? 8192 : budget))
        if (start && body.charCodeAt(start) >= 0xdc00 && body.charCodeAt(start) <= 0xdfff) ++start
        // A slice alone can retain a much larger tool result in the JS heap.
        const part = start ? Buffer.from(body.slice(start)).toString() : body.toWellFormed()
        if (!part) { budget = 0; continue }
        const row = { role, text: part }
        if (start) clipped.set(row, start)
        messages.push(row)
        budget -= part.length
    }
    const last = t.runs.reduce((a, b) => a && a.ordinal > b.ordinal ? a : b, null)
    const status = t.runs.some(active) ? "running" : last?.status === "failed" ? "failed" : "idle"
    const slug = t.thread?.modelSelection?.model
    const model = typeof slug === "string" && slug.length <= 256 && !/[\u0000-\u001f\u007f]/.test(slug) ? slug : ""
    return { event: "chat.state", session, status, model, messages: messages.reverse(), approvals }
}

// Keep a contiguous run of old rows, optionally trimming its first line and
// extending its last. Everything beyond that run is replaced by the new tail.
// A rewrite, reorder or changed role simply retains fewer rows.
function delta(previous, current) {
    const before = previous.messages, after = current.messages
    let skip = 0, trim = 0, keep = 0, append = ""
    const first = after[0]
    if (first) {
        for (let i = 0; i < before.length; i++) {
            const row = before[i]
            const cut = (clipped.get(first) || 0) - (clipped.get(row) || 0)
            if (first.role === row.role && cut >= 0 && cut < row.text.length && first.text.startsWith(row.text.slice(cut))) {
                skip = i
                trim = cut
                break
            }
        }
    }
    while (keep < after.length && skip + keep < before.length) {
        const old = before[skip + keep], next = after[keep]
        const retained = !keep && trim ? old.text.slice(trim) : old.text
        if (next.role !== old.role || !next.text.startsWith(retained)) break
        ++keep
        if (next.text.length > retained.length) {
            append = next.text.slice(retained.length)
            break
        }
    }
    const { session, status, model, approvals } = current
    if (!skip && !trim && !append && keep === before.length && keep === after.length &&
        previous.status === status && previous.model === model && JSON.stringify(previous.approvals) === JSON.stringify(approvals)) return
    const trimBytes = trim ? Buffer.byteLength(before[skip].text.slice(0, trim)) : 0
    return { event: "chat.delta", session, skip, keep, trimBytes, append, messages: after.slice(keep), status, model, approvals }
}

// One encoder per subscription. An explicit attach always gets a complete
// base even if the latest projection has not changed since a lost update.
export function chatStream(emit, incremental) {
    let last, sequence = 0
    return function publish(current, reset = false, enable = incremental) {
        incremental = enable
        if (!incremental) {
            last = undefined
            emit(current)
            return
        }
        const frame = last && !reset ? delta(last, current) : current
        if (!frame) return
        emit({ ...frame, sequence: ++sequence })
        last = current
    }
}
