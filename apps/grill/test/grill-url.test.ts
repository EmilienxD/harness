import assert from "node:assert/strict";
import test from "node:test";
import {
  canonicalInterviewUrl,
  canonicalSessionUrl,
  DEFAULT_GRILL_URL,
  parseInterviewReference,
} from "../src/lib/grill-url.ts";

test("publication links accept a configured origin with a trailing slash", (t) => {
  const previous = process.env["HARNESS_GRILL_URL"];
  t.after(() => {
    if (previous === undefined) delete process.env["HARNESS_GRILL_URL"];
    else process.env["HARNESS_GRILL_URL"] = previous;
  });
  process.env["HARNESS_GRILL_URL"] = "https://harness-green-gamma.vercel.app/";
  assert.equal(
    canonicalSessionUrl("pi", "session", "https://preview.example"),
    "https://harness-green-gamma.vercel.app/?session=pi%3Asession",
  );
  assert.equal(
    canonicalInterviewUrl("11111111-1111-4111-8111-111111111111", "https://preview.example"),
    "https://harness-green-gamma.vercel.app/?interview=11111111-1111-4111-8111-111111111111",
  );

  process.env["HARNESS_GRILL_URL"] = "https://harness-green-gamma.vercel.app";
  assert.equal(canonicalSessionUrl("pi", "session"), "https://harness-green-gamma.vercel.app/?session=pi%3Asession");

  for (const invalid of ["https://example.com/path", "https://example.com/?query=1", "https://example.com/#fragment"]) {
    process.env["HARNESS_GRILL_URL"] = invalid;
    assert.throws(() => canonicalSessionUrl("pi", "session"));
    assert.throws(() => canonicalInterviewUrl("11111111-1111-4111-8111-111111111111"));
  }

  delete process.env["HARNESS_GRILL_URL"];
  assert.equal(
    canonicalSessionUrl("pi", "a/b", "https://request.example"),
    "https://request.example/?session=pi%3Aa%2Fb",
  );
  assert.equal(canonicalSessionUrl("pi", "session"), `${DEFAULT_GRILL_URL}/?session=pi%3Asession`);
  assert.equal(
    canonicalInterviewUrl("11111111-1111-4111-8111-111111111111"),
    `${DEFAULT_GRILL_URL}/?interview=11111111-1111-4111-8111-111111111111`,
  );
});

test("parseInterviewReference resolves UUIDs, board URLs, and legacy provider:session aliases unambiguously", () => {
  const id = "11111111-1111-4111-8111-111111111111";
  assert.deepEqual(parseInterviewReference(id), { kind: "interview", id });
  assert.deepEqual(parseInterviewReference(`https://grill.example/?interview=${id}`), { kind: "interview", id });
  assert.deepEqual(parseInterviewReference("claude:sess-123"), {
    kind: "legacy",
    provider: "claude",
    sessionId: "sess-123",
  });
  assert.deepEqual(parseInterviewReference("https://grill.example/?session=chatgpt%3Asess%2F42"), {
    kind: "legacy",
    provider: "chatgpt",
    sessionId: "sess/42",
  });
  assert.equal(parseInterviewReference(""), null);
  assert.equal(parseInterviewReference("not-a-valid-ref"), null);
});
