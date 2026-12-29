import assert from "node:assert/strict"
import { existsSync, mkdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { search } from "../search.mjs"

export async function checkSearch(c, root) {
    const dir = join(root, "lookup")
    const query = "test.literal"
    mkdirSync(dir)
    try {
        writeFileSync(join(dir, "utf8.txt"), "hello\n💡 Test.Literal!\nTestXLiteral\n")
        writeFileSync(join(dir, ".gitignore"), "ignored.txt\n")
        writeFileSync(join(dir, "ignored.txt"), query)
        writeFileSync(join(dir, ".env.local"), query)
        symlinkSync("utf8.txt", join(dir, "alias"))
        assert.deepEqual((await c.rpc("file.search", { query: "lookup" })).paths.sort(),
            ["lookup/.gitignore", "lookup/utf8.txt"])
        const result = await c.rpc("file.searchContents", { query })
        assert.deepEqual(result.matches, [{ path: "lookup/utf8.txt", line: 2, offset: 5,
            matched: "Test.Literal", snippet: "💡 Test.Literal!" }])
        await c.rpc("file.searchContents", { cwd: dir, query }, "wrong_project")
        await c.rpc("file.searchContents", { query: "line\nbreak" }, "invalid_query")
        await c.rpc("file.searchContents", { query: "a".repeat(513) }, "invalid_query")
        // Inject hostile paths, including a symlink, to verify no snippet
        // ever leaves the checkout or crosses the private state boundary.
        const fake = async () => ({ matches: ["../private", "/etc/hosts", "escape", "lookup/alias",
            "lookup/.env.local", "lookup/utf8.txt"].map(path => ({
            path, lineNumber: 1, lineContent: "secret", matchRanges: [{ start: 0, end: 6 }],
        })) })
        const filtered = await search(fake, root, dir, "file.searchContents", "secret")
        assert.deepEqual(filtered.matches, [])
        console.log("ok   file-only lookup, literal Unicode search, ignore rules and path containment")
    } finally { rmSync(dir, { recursive: true, force: true }) }
}

// Hold the actual pinned server's git grep while sending input to a live PTY.
// The command must execute before grep is released, independent of host speed.
export function installSearchGate(bin) {
    const git = join(bin, "git")
    writeFileSync(git, `#!/bin/sh
for arg do
    if [ "$arg" = "bos-hold-search-check" ]; then
        touch "$HOME/running-search"
        n=0
        while [ -e "$HOME/running-search" ] && [ "$n" -lt 200 ]; do
            sleep .05
            n=$((n+1))
        done
    fi
done
exec /usr/bin/git "$@"
`, { mode: 0o700 })
}
export async function checkConcurrentSearch(c, term, home) {
    const gate = join(home, "running-search")
    const marker = join(home, "terminal-answered")
    const pending = c.rpc("file.searchContents", { query: "bos-hold-search-check" })
    try {
        await waitFor(gate)
        const start = Date.now()
        await c.rpc("terminal.input", { ...term, data: 'touch "$HOME/terminal-answered"\r' })
        await waitFor(marker)
        console.log("ok   live PTY accepted input while git grep was blocked,", Date.now() - start, "ms")
    } finally {
        rmSync(gate, { force: true })
        await pending
    }
}
async function waitFor(path) {
    for (let i = 0; i < 250; i++) {
        if (existsSync(path)) return
        await new Promise(resolve => setTimeout(resolve, 10))
    }
    throw Error("Timed out waiting for " + path)
}
