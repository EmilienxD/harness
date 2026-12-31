import assert from "node:assert/strict";
import { test } from "node:test";
import { piRoute, type Turn } from "../tools/staged-pairing/scenario.js";
import { runStagedPairing } from "../tools/staged-pairing/run.js";

test("reject unexpected tool history without disclosing it", () => {
  const turns = new Map<string, Turn>([["private", {answer:"Discuss privately."}]]);
  assert.throws(() => piRoute(turns, "bash", {
    model: "pi-e2e", codeMode: false, sessionId: null, requestKind: null, tools: [],
    input: [{role:"user", content:"[PAIR:private]"}, {type:"function_call", arguments:"private fixture data"}],
  }), err => err instanceof Error && err.message.includes("unexpected pairing tool history") && !err.message.includes("private fixture data"));
});

test("independently opened Claude and Pi conversations exchange selective, persistent messages", {timeout:300_000}, async()=>{
  assert.deepEqual(await runStagedPairing(), {parentRequests:9, childRequests:15, messages:6});
});

for (const scope of ["project", "user"] as const) {
  test(`wheel-backed ${scope} install: Claude and Pi discover three skills and exchange ordered messages`, {timeout:300_000}, async()=>{
    assert.deepEqual(await runStagedPairing(scope), {parentRequests:9, childRequests:15, messages:6});
  });
}
