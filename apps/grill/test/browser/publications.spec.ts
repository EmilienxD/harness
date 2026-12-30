import { createHash, randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test("identical files under different references publish and survive partial-upload retries", async ({
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "Publication is viewport independent");
  const headers = { Authorization: "Bearer 1234", "Idempotency-Key": randomUUID() };
  const bytes = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a3ioAAAAASUVORK5CYII=",
    "base64",
  );
  const digest = createHash("sha256").update(bytes).digest("hex");
  const references = ["assets/first.png", "assets/second.png"];
  let interviewId = "";
  const buildInput = (expectedRoundId: string) => ({
    provider: "chatgpt",
    title: "Duplicate image publication acceptance",
    expected_round_id: expectedRoundId,
    expected_submission_version: 1,
    schema_version: 1,
    payload: {
      questions: [
        {
          id: "Q1",
          question: "Compare the screenshots",
          explanation_html: references.map((reference) => `<img src="${reference}" alt="Screenshot">`).join(""),
          recommendation: "A",
          options: [{ letter: "A", label: "Proceed", detail: "Continue" }],
        },
      ],
    },
    assets: references.map((reference) => ({
      reference,
      media_type: "image/png",
      byte_size: bytes.length,
      sha256: digest,
    })),
  });
  type Target = { reference: string; path: string; signed_url: string };
  const upload = async (target: Target) => {
    const response = await request.put(target.signed_url, {
      headers: { "Content-Type": "image/png", "x-upsert": "false" },
      data: bytes,
    });
    expect(response.ok(), await response.text()).toBeTruthy();
  };
  try {
    const created = await request.post("/api/v1/interviews", {
      headers: { Authorization: "Bearer 1234" },
      data: { title: "Duplicate image publication acceptance", provider: "chatgpt" },
    });
    expect(created.status(), await created.text()).toBe(201);
    interviewId = (await created.json()).interview.id;

    const initialHeaders = { Authorization: "Bearer 1234", "Idempotency-Key": randomUUID() };
    const initial = await request.post(`/api/v1/interviews/${interviewId}/publications/prepare`, {
      headers: initialHeaders,
      data: {
        provider: "chatgpt",
        title: "Duplicate image publication acceptance",
        schema_version: 1,
        assets: [],
        payload: {
          questions: [
            {
              id: "Q1",
              question: "Compare the screenshots",
              explanation_html: "<p>Initial round.</p>",
              recommendation: "A",
              options: [{ letter: "A", label: "Proceed", detail: "Continue" }],
            },
          ],
        },
      },
    });
    expect(initial.ok(), await initial.text()).toBeTruthy();
    const initialCommit = await request.post(`/api/v1/publications/${(await initial.json()).publication.id}/commit`, {
      headers: initialHeaders,
      data: {},
    });
    expect(initialCommit.ok(), await initialCommit.text()).toBeTruthy();
    const initialRoundId = (await initialCommit.json()).round_id as string;

    // Submit Round 1 so Round 2 has a valid submitted predecessor.
    expect(
      (
        await request.put(`/api/v1/rounds/${initialRoundId}/answers/Q1`, {
          headers: { Authorization: "Bearer 1234" },
          data: { selected_option: "A", note: null, state: "queued" },
        })
      ).ok(),
    ).toBeTruthy();
    const preview = await (
      await request.post(`/api/v1/rounds/${initialRoundId}/prompt-preview`, {
        headers: { Authorization: "Bearer 1234" },
        data: {},
      })
    ).json();
    expect(
      (
        await request.post(`/api/v1/rounds/${initialRoundId}/submissions`, {
          headers: { Authorization: "Bearer 1234", "Idempotency-Key": randomUUID() },
          data: { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
        })
      ).status(),
    ).toBe(201);

    const input = buildInput(initialRoundId);
    const prepare = async () => {
      const response = await request.post(`/api/v1/interviews/${interviewId}/publications/prepare`, {
        headers,
        data: input,
      });
      expect(response.ok(), await response.text()).toBeTruthy();
      return (await response.json()) as { publication: { id: string }; upload_targets: Target[] };
    };

    const first = await prepare();
    expect(first.upload_targets).toHaveLength(2);
    expect(new Set(first.upload_targets.map((target) => target.path)).size).toBe(2);
    const repeated = await prepare();
    expect(repeated.publication.id).toBe(first.publication.id);
    expect(repeated.upload_targets.map((target) => target.path)).toEqual(
      first.upload_targets.map((target) => target.path),
    );
    await upload(first.upload_targets[0]!);
    const resumed = await prepare();
    expect(resumed.upload_targets.map((target) => target.reference)).toEqual([references[1]]);
    expect(resumed.upload_targets[0]!.path).toBe(first.upload_targets[1]!.path);
    await upload(resumed.upload_targets[0]!);
    expect((await prepare()).upload_targets).toHaveLength(0);

    const commit = async () => {
      const response = await request.post(`/api/v1/publications/${first.publication.id}/commit`, { headers, data: {} });
      expect(response.ok(), await response.text()).toBeTruthy();
      return (await response.json()) as { round_id: string };
    };
    const committed = await commit();
    expect((await commit()).round_id).toBe(committed.round_id);
    const response = await request.get(`/api/v1/rounds/${committed.round_id}`, { headers });
    expect(response.ok()).toBeTruthy();
    const { round } = await response.json();
    expect(round.assets).toHaveLength(2);
    expect(round.assets.map((asset: { original_reference: string }) => asset.original_reference).sort()).toEqual(
      references,
    );
    for (const asset of round.assets) {
      const image = await request.get(`/api/v1/assets/${asset.id}`, { headers });
      expect(image.ok()).toBeTruthy();
      expect(await image.body()).toEqual(bytes);
    }
    const interviewResponse = await request.get(`/api/v1/interviews/${interviewId}`, { headers });
    expect((await interviewResponse.json()).rounds).toHaveLength(2);
  } finally {
    if (interviewId) {
      const removed = await request.delete(`/api/v1/interviews/${interviewId}`, { headers });
      expect([200, 404]).toContain(removed.status());
    }
  }
});
