// The checkout host owns search. Never hand a workspace path or regex from
// the desktop to grep, and never forward raw BloodCode match objects.
import { realpath, stat } from "node:fs/promises"
import { isAbsolute, join, relative } from "node:path"
import { fault } from "./service.mjs"

const limit = 100
export const isSearch = op => op === "file.search" || op === "file.searchContents"

const privateName = /^(?:\.git|\.hg|\.svn|\.ssh|\.gnupg|\.aws|\.npmrc|\.netrc|\.env(?:\..*)?|id_(?:rsa|dsa|ecdsa|ed25519)|credentials(?:\.json)?|.*\.(?:pem|p12|pfx|key))$/i

// searchEntries and searchContents both respect VCS exclusions. Also reject
// aliases, hidden credentials and state files even when explicitly tracked.
async function safeFile(root, state, path) {
    if (typeof path !== "string" || path.length > 4096 || isAbsolute(path) ||
        /[\x00-\x1f\x7f]/.test(path) || path.split("/").some(part =>
            !part || part === "." || part === ".." || privateName.test(part))) return false
    const name = join(root, path)
    if (!/^\.\.(?:\/|$)/.test(relative(state, name))) return false
    try {
        return await realpath(name) === name && (await stat(name)).isFile()
    } catch { return false } // Entries can disappear during indexing.
}

function textHit(path, { lineNumber, lineContent: line, matchRanges }, query) {
    if (!Number.isSafeInteger(lineNumber) || lineNumber < 1 || typeof line !== "string" ||
        line.length > 512 || !Array.isArray(matchRanges)) return
    const { start, end } = matchRanges[0] || {}
    // Both BloodCode ranges and JS slice indices count UTF-16 code units.
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 ||
        end <= start || end > line.length) return
    const match = line.slice(start, end)
    if (!match.isWellFormed() || match.toLowerCase() !== query.toLowerCase()) return
    const before = line.slice(0, start)
    const from = Math.max(0, start - 32), to = Math.min(line.length, end + 64)
    const snippet = (from ? "…" : "") + line.slice(from, to).toWellFormed().replace(/[\x00-\x1f\x7f]/g, " ").trim() +
        (to < line.length ? "…" : "")
    return { path, line: lineNumber, offset: Buffer.byteLength(before), matched: match, snippet }
}

export async function search(call, root, state, op, query) {
    const contents = op === "file.searchContents"
    if (Buffer.byteLength(query) > 512 || /[\r\n]/.test(query))
        throw fault("invalid_query", "Use a single line of up to 512 bytes.")
    if (contents && !query.trim()) return { matches: [], truncated: false }
    const spec = { cwd: root, query, limit }
    const result = contents
        ? await call("projects.searchContents", { ...spec, caseSensitive: false, wholeWord: false, useRegex: false })
        : await call("projects.searchEntries", { ...spec, kind: "file" })
    const rows = contents ? result.matches : result.entries
    if (!Array.isArray(rows)) throw fault("search_failed", "Search results are unavailable.")
    const checked = new Map()
    let truncated = !!result.truncated || rows.length > limit
    const hits = await Promise.all(rows.slice(0, limit).map(async row => {
        if (!contents && row.kind !== "file") return
        const path = row.path?.replace(/^\.\//, "")
        if (!checked.has(path)) checked.set(path, safeFile(root, state, path))
        if (!await checked.get(path)) return
        if (!contents) return path
        const hit = textHit(path, row, query)
        // The server can return a line whose first match exceeds its preview.
        if (!hit) truncated = true
        return hit
    }))
    return { [contents ? "matches" : "paths"]: hits.filter(Boolean), truncated }
}
