import { execSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { createClient } from "@supabase/supabase-js";
import { expect, test } from "@playwright/test";

const local = JSON.parse(execSync("npx supabase status -o json", { encoding: "utf8" }));
if (!new URL(local.API_URL).hostname.match(/^(127\.0\.0\.1|localhost)$/))
  throw new Error("Egress acceptance requires local Supabase");
const database = createClient(local.API_URL, local.SERVICE_ROLE_KEY, {
  auth: { persistSession: false, autoRefreshToken: false },
});

test("large rounds and submission history do not grow idle polling, summaries or cached updates", async ({
  request,
}) => {
  const headers = { Authorization: "Bearer 1234" };
  let interviewId = "";
  const changes = async () => {
    const response = await request.get("/api/v1/changes", { headers });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json() as Promise<{ content: string; presence?: unknown }>;
  };
  const initial = await changes();
  expect(initial.presence).toBeUndefined();
  try {
    const created = await request.post("/api/v1/interviews", {
      headers,
      data: { title: "Egress acceptance", provider: "chatgpt" },
    });
    expect(created.status(), await created.text()).toBe(201);
    interviewId = (await created.json()).interview.id;

    const key = randomUUID();
    const prepared = await request.post(`/api/v1/interviews/${interviewId}/publications/prepare`, {
      headers: { ...headers, "Idempotency-Key": key },
      data: {
        provider: "chatgpt",
        schema_version: 1,
        payload: {
          questions: [
            {
              id: "Q1",
              question: "A large explanation",
              explanation_html: `<p>${"Context. ".repeat(40_000)}</p>`,
              recommendation: "A",
              options: [{ letter: "A", label: "Continue", detail: "Proceed" }],
            },
          ],
        },
      },
    });
    expect(prepared.ok(), await prepared.text()).toBeTruthy();
    const committed = await request.post(`/api/v1/publications/${(await prepared.json()).publication.id}/commit`, {
      headers: { ...headers, "Idempotency-Key": key },
      data: {},
    });
    expect(committed.ok(), await committed.text()).toBeTruthy();
    const roundId = (await committed.json()).round_id as string;
    const published = await changes();
    expect(published.content).not.toBe(initial.content);

    const full = await request.get(`/api/v1/rounds/${roundId}`, { headers });
    expect((await full.body()).byteLength).toBeGreaterThan(300_000);
    const metadata = await database.from("grill_round_answer_options").select("*").eq("id", roundId).single();
    expect(metadata.error).toBeNull();
    expect(Buffer.byteLength(JSON.stringify(metadata.data))).toBeLessThan(400);

    const saved = await request.put(`/api/v1/rounds/${roundId}/answers/Q1`, {
      headers,
      data: { selected_option: "A", note: "Saved across devices", state: "queued" },
    });
    expect(saved.ok()).toBeTruthy();
    const answered = await changes();
    expect(answered.content).not.toBe(published.content);
    const notes = await request.put(`/api/v1/rounds/${roundId}/answers/Notes`, {
      headers,
      data: { selected_option: null, note: "Separate round notes", state: "queued" },
    });
    expect(notes.ok()).toBeTruthy();

    const history = await database
      .from("grill_prompt_snapshots")
      .insert(Array.from({ length: 50 }, () => ({ round_id: roundId, prompt: "x".repeat(20_000), reason: "copy" })));
    expect(history.error).toBeNull();
    const cached = await request.get(`/api/v1/rounds/${roundId}`, {
      headers: { ...headers, "X-Grill-Content": "cached" },
    });
    expect(cached.ok(), await cached.text()).toBeTruthy();
    expect((await cached.body()).byteLength).toBeLessThan(1_200);
    const cachedRound = (await cached.json()).round;
    expect(cachedRound.payload).toBeUndefined();
    expect(cachedRound.answers).toHaveLength(2);
    expect(cachedRound.latest_submission_version).toBe(0);

    const preview = await (
      await request.post(`/api/v1/rounds/${roundId}/prompt-preview`, { headers, data: {} })
    ).json();
    const submitted = await request.post(`/api/v1/rounds/${roundId}/submissions`, {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
    });
    expect(submitted.status()).toBe(201);
    const sent = await request.get(`/api/v1/rounds/${roundId}`, {
      headers: { ...headers, "X-Grill-Content": "cached" },
    });
    expect((await sent.body()).byteLength).toBeLessThan(1_200);
    expect((await sent.json()).round.latest_submission_version).toBe(1);

    const status = await request.get(`/api/v1/rounds/${roundId}/status`, { headers });
    expect(status.ok()).toBeTruthy();
    expect((await status.body()).byteLength).toBeLessThan(512);

    // Measure the database response itself, not just the smaller Vercel API result.
    const summary = await database.from("grill_session_summaries").select("*").eq("id", interviewId).single();
    expect(summary.error).toBeNull();
    expect(Buffer.byteLength(JSON.stringify(summary.data))).toBeLessThan(800);
    expect(summary.data.question_count).toBe(1);
    expect(summary.data.answered_count).toBe(1);
    const list = await request.get("/api/v1/sessions", { headers }).then((response) => response.json());
    expect(list.sessions.find((item: { id: string }) => item.id === interviewId).answered_count).toBe(1);

    // Measure constant-size idle polling response without any relay heartbeats.
    const response = await fetch(`${local.API_URL}/rest/v1/rpc/grill_board_changes`, {
      method: "POST",
      headers: {
        apikey: local.SERVICE_ROLE_KEY,
        Authorization: `Bearer ${local.SERVICE_ROLE_KEY}`,
        "Content-Type": "application/json",
      },
      body: "{}",
    });
    expect(response.ok).toBeTruthy();
    const bytes = Buffer.byteLength(await response.text());
    expect(bytes).toBeLessThan(64);
    const idleWireBytes =
      bytes + Buffer.byteLength([...response.headers].map(([name, value]) => `${name}: ${value}\r\n`).join("")) + 32;
    const monthlyIdleBytes = idleWireBytes * ((30 * 24 * 60 * 60) / 2);
    expect(monthlyIdleBytes).toBeLessThan(2_000_000_000);
    console.log(
      `Continuous board poll: ${(monthlyIdleBytes / 1e9).toFixed(2)} GB/month of local HTTP responses including headers`,
    );

    const beforeDelete = await changes();
    expect((await request.delete(`/api/v1/interviews/${interviewId}`, { headers })).ok()).toBeTruthy();
    expect((await changes()).content).not.toBe(beforeDelete.content);
  } finally {
    if (interviewId) await request.delete(`/api/v1/interviews/${interviewId}`, { headers });
  }
});
