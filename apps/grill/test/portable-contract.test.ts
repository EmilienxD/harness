import assert from "node:assert/strict";
import test from "node:test";
import { createInterviewSchema, portablePublicationSchema, submitRoundSchema } from "../src/lib/grill-contract.ts";

const samplePayload = {
  questions: [
    {
      id: "Q1",
      question: "Pick a transport",
      explanation_html: "<p>Compare options.</p>",
      recommendation: "A",
      options: [
        { letter: "A", label: "Durable HTTP", detail: "Works offline and across agents" },
        { letter: "B", label: "Live relay", detail: "Requires a connected local session" },
      ],
    },
  ],
};

test("createInterviewSchema accepts known, unknown, and omitted provider metadata", () => {
  assert.equal(createInterviewSchema.parse({}).provider, undefined);
  assert.equal(createInterviewSchema.parse({ provider: null }).provider, null);
  assert.equal(createInterviewSchema.parse({ provider: "   " }).provider, null);
  assert.equal(createInterviewSchema.parse({ provider: "antigravity" }).provider, "antigravity");
  assert.equal(createInterviewSchema.parse({ provider: "custom-agent-99" }).provider, "custom-agent-99");
  assert.equal(
    createInterviewSchema.parse({ title: "API refactor", project: { name: "harness" } }).title,
    "API refactor",
  );
});

test("portablePublicationSchema enforces paired predecessor preconditions and accepts arbitrary providers", () => {
  const round1 = portablePublicationSchema.safeParse({
    provider: "antigravity",
    schema_version: 1,
    payload: samplePayload,
  });
  assert.equal(round1.success, true);
  assert.equal(round1.data.expected_round_id, null);
  assert.equal(round1.data.expected_submission_version, null);

  const round2 = portablePublicationSchema.safeParse({
    provider: "brand-new-agent",
    expected_round_id: "11111111-1111-4111-8111-111111111111",
    expected_submission_version: 2,
    schema_version: 1,
    payload: samplePayload,
  });
  assert.equal(round2.success, true);

  const halfPrecondition1 = portablePublicationSchema.safeParse({
    expected_round_id: "11111111-1111-4111-8111-111111111111",
    expected_submission_version: null,
    schema_version: 1,
    payload: samplePayload,
  });
  assert.equal(halfPrecondition1.success, false);

  const halfPrecondition2 = portablePublicationSchema.safeParse({
    expected_round_id: null,
    expected_submission_version: 1,
    schema_version: 1,
    payload: samplePayload,
  });
  assert.equal(halfPrecondition2.success, false);

  const zeroVersion = portablePublicationSchema.safeParse({
    expected_round_id: "11111111-1111-4111-8111-111111111111",
    expected_submission_version: 0,
    schema_version: 1,
    payload: samplePayload,
  });
  assert.equal(zeroVersion.success, false);
});

test("submitRoundSchema requires a non-empty reviewed prompt", () => {
  assert.equal(submitRoundSchema.safeParse({ expected_prompt: "Q1: A." }).success, true);
  assert.equal(submitRoundSchema.safeParse({ expected_prompt: "" }).success, false);
});
