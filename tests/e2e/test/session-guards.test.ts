import test from "node:test";
import assert from "node:assert/strict";
import { runClaudeCoexistingGuardsRetry, runCodexSessionGuards } from "../tools/session-guards/run.js";
import { guardProgress } from "../tools/session-guards/scenario.js";

test("guard scenarios reject unexpected and incomplete histories with redacted diagnostics", () => {
  for (const provider of ["claude", "chatgpt"] as const) {
    const call = provider === "claude" ? { type: "tool_use", id: "unknown-private-id", input: { secret: "private-payload" } } : { type: "function_call", call_id: "unknown-private-id", arguments: "private-payload" };
    const result = provider === "claude" ? { type: "tool_result", tool_use_id: "unknown-private-id" } : { type: "function_call_output", call_id: "unknown-private-id" };
    for (const history of [[call], [call, result]]) assert.throws(() => guardProgress(history, 3, provider), error => {
      assert.ok(error instanceof Error);
      assert.equal(/unknown-private-id|private-payload/.test(error.message), false);
      return true;
    });
  }
});

test("real Claude coexisting guards deny protected writes, permit draft retry, and emit comment feedback", { timeout: 120_000 }, runClaudeCoexistingGuardsRetry);
test("real Codex keeps session policies while shell tools run in a child directory", { timeout: 120_000 }, runCodexSessionGuards);
