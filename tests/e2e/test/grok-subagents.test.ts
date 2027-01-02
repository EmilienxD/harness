import assert from "node:assert/strict";
import test from "node:test";
import {
  runGrokAcpHandshakeJourney,
  runGrokHeadlessWorkersJourney,
  runGrokPiPairingJourney,
} from "../tools/grok-subagents/run.js";

test("real Grok Build ACP stdio handshake returns protocolVersion 1 and exits cleanly", { timeout: 60_000 }, async () => {
  const result = await runGrokAcpHandshakeJourney();
  assert.equal(result.protocolVersion, 1);
  assert.equal(result.code, 0);
});

test("real Grok Build headless workers support --provider grok and --provider cursor alias with native resume", { timeout: 180_000 }, async () => {
  const result = await runGrokHeadlessWorkersJourney();
  assert.equal(result.inferenceRequests, 4);
});

test("real Grok Build parent and Pi partner discover installed pairing skills and exchange ordered messages", { timeout: 180_000 }, async () => {
  const result = await runGrokPiPairingJourney();
  assert.deepEqual(result, { grokRequests: 4, piRequests: 4, messages: 2 });
});
