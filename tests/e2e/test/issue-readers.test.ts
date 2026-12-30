import assert from "node:assert/strict";
import test from "node:test";

import { runIssueReadersJourney, runIssueReadersStrictFailureJourney } from "../tools/issue-readers/run.js";

for (const [skill, failure] of [
  ["address", "dirty"], ["address", "exception"], ["address", "timeout"],
  ["review", "dirty"], ["review", "exception"], ["review", "timeout"],
] as const) {
  test(`issue-readers ${skill} --strict ${failure} exits 2 without mutating the repo`, { timeout: 60_000 }, async () => {
    const result = await runIssueReadersStrictFailureJourney(failure, skill);
    assert.equal(result.code, 2);
    assert.ok(result.stderr.length > 0);
    assert.equal(result.fileContent, failure === "dirty" ? "uncommitted\n" : "before\n");
  });
}

for (const platform of ["claude", "chatgpt"] as const) {
  const cliName = platform === "claude" ? "Claude Code" : "Codex";
  test(`issue-readers runs bundled context script for address and review in a resumed real ${cliName} session`, async () => {
    const result = await runIssueReadersJourney(platform);
    assert.deepEqual(result.checkpoints, [
      "address-prepare", "address-read", "address-write", "address-stage", "address-commit",
      "address-complete", "review-prepare", "review-complete",
    ]);
    assert.equal(result.fileContent, "addressed issue 42\n");
    assert.equal(result.commitSubject, "Address fixture issue 42");
    assert.match(result.reviewText, /reviewed the issue 42 commit/iu);
    assert.equal(result.unexpectedRequests, 0);
  });
}
