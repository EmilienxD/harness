/** Explicit live gate: keep native tool permissions; rejection is not a pass. */
import assert from "node:assert/strict";
import { runStagedPairing } from "./run.js";

runStagedPairing("project", "chatgpt").then(result => {
  assert.deepEqual(result, {parentRequests:9, childRequests:15, messages:6});
  console.log("Verified installed Codex parent and independent Pi child, six durable messages.");
}).catch(err => {
  // The runner reports only sanitized checkpoints, never credentials or tool output.
  console.error(err instanceof Error ? err.message : "Codex pairing failed");
  process.exitCode = 1;
});
