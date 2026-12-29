import { preview } from "./preview.mjs"
import assert from "node:assert/strict"
assert.deepEqual(preview("name,score\nMay,10"), [{name: "May", score: "10"}])
console.log("Passed: CSV header mapping")
assert.equal(preview("name,score\n" + "May,10\n".repeat(30)).length, 25)
console.log("Passed: preview row limit")
