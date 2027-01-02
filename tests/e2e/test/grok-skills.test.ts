import assert from "node:assert/strict";
import test from "node:test";
import { runGrokSkillsJourney } from "../tools/grok-skills/run.js";

test("real Grok Build discovers project audit skill, injects manually_attached_skills, checks mid-prompt forms, coexists with ~/.cursor/skills, and uninstalls cleanly", { timeout: 120_000 }, async () => {
  const result = await runGrokSkillsJourney("project", "grok");
  assert.equal(result.inferenceRequests, 3);
  const leading = result.observedPrompts.find((entry) => entry.label === "leading-slash");
  const midAt = result.observedPrompts.find((entry) => entry.label === "mid-at");
  const midSlash = result.observedPrompts.find((entry) => entry.label === "mid-slash");
  assert.equal(leading?.hasManuallyAttached, true);
  assert.equal(leading?.hasAuditPath, true);
  assert.equal(midAt?.hasManuallyAttached, false);
  assert.equal(midAt?.hasAuditPath, true);
  assert.equal(midSlash?.hasManuallyAttached, false);
  assert.equal(midSlash?.hasAuditPath, true);
});

test("real Grok Build discovers user-scope audit skill installed via --platform cursor alias and uninstalls cleanly", { timeout: 120_000 }, async () => {
  const result = await runGrokSkillsJourney("user", "cursor");
  assert.equal(result.inferenceRequests, 1);
  assert.equal(result.observedPrompts[0]?.hasManuallyAttached, true);
});
