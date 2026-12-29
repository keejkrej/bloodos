// Replaces the pinned offline provider's turn only inside the private desktop
// test. A prompt and 99 replies make a 100-message history with no inference.
async function turn({ threadId }) {
    const turnId = `stand-in-turn-${process.pid}-${turns}`
    const tell = (method, params) => send({ method, params: { threadId, turnId, ...params }, emittedAtMs: now() })
    tell("turn/started", { turn: { id: turnId, items: [], status: "inProgress", error: null } })
    for (let i = 1; i <= 99; ++i) {
        const item = { type: "agentMessage", id: `history-${turnId}-${i}`, phase: i === 99 ? "final_answer" : "commentary" }
        const text = `Offline message ${i}\n` + "The importer accepts user names and correctly trims malformed rows. ".repeat(4)
        tell("item/started", { item: { ...item, text: "" }, startedAtMs: now() })
        tell("item/agentMessage/delta", { itemId: item.id, delta: text })
        tell("item/completed", { item: { ...item, text }, completedAtMs: now() })
    }
    tell("turn/completed", { turn: { id: turnId, items: [], status: "completed", error: null } })
}
