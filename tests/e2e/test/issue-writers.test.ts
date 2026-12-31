import assert from "node:assert/strict";
import test from "node:test";

import { runPiIssueWriters } from "../tools/pi-issues/run.js";
import { previewInClaude, runIssueWritersJourney } from "../tools/issue-writers/run.js";

for (const platform of ["claude", "chatgpt"] as const) {
  const direction = platform === "claude" ? "Claude Code to Codex" : "Codex to Claude Code";
  test(`issue-writers portable batch drafts, dry-runs offline, and publishes verified native graph across providers: ${direction}`, async (t) => {
    const result = await runIssueWritersJourney(platform);
    assert.deepEqual(result.checkpoints, [
      "draft-start", "draft-check-storage", "draft-write-spec", "draft-write-child", "draft-complete",
      "publish-list", "publish-dry", "publish-live", "publish-complete",
    ]);
    assert.equal(result.hooksInstalled, false);
    assert.equal(result.gitignoreUntouched, true);
    if (result.restrictedGitMetadata) {
      assert.equal(platform, "chatgpt"); assert.equal(process.platform, "win32");
      assert.equal(result.gitExcludeConfigured, false);
      t.diagnostic("Workspace-write protected Git metadata; Git verified the drafts-only fallback.");
    } else assert.equal(result.gitExcludeConfigured, true);
    assert.equal(result.dryRunMadeGhCalls, false);
    assert.equal(result.batchExistsAfterPublish, false);
    assert.equal(result.foreignBatchPreserved, true);
    assert.equal(result.published.length, 2);

    const [spec, child] = result.published;
    assert.equal(spec!.number, 101);
    assert.equal(spec!.title, "Fixture Platform Spec");
    assert.deepEqual(spec!.labels, ["[AI]-spec"]);

    assert.equal(child!.number, 102);
    assert.equal(child!.title, "Implement portable publisher");
    assert.deepEqual(child!.labels, ["[AI]-basic-difficulty", "[AI]-afk"]);
    assert.equal(child!.parent, 101);
    assert.deepEqual(child!.blockedBy, [101]);
    assert.match(child!.body, /requirements in #101/iu);
    assert.equal(child!.body.includes("## Parent"), false);
    assert.equal(child!.body.includes("<!--"), false);
    assert.equal(result.unexpectedRequests, 0);
  });
}

test("Pi to Claude Code: fresh native read-only preview, then Pi reviews changes before publishing", async () => {
  await runPiIssueWriters("project", previewInClaude);
});
