import { createHash, randomUUID } from "node:crypto";
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

const AUTH = { Authorization: "Bearer 1234" };

const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a3ioAAAAASUVORK5CYII=",
  "base64",
);
const TINY_PNG_SHA256 = createHash("sha256").update(TINY_PNG).digest("hex");

function diagramFigure(id: string, source: string) {
  return `<figure data-grill-diagram="${id}"><pre class="mermaid">${source}</pre><figcaption>${id}</figcaption></figure>`;
}

async function authenticateBrowser(page: Page, request: APIRequestContext) {
  const access = await request.post("/api/v1/access", { data: { code: "1234" } });
  expect(access.ok()).toBeTruthy();
  await page.context().addCookies((await request.storageState()).cookies);
}

async function createInterview(
  request: APIRequestContext,
  body: { title?: string; provider?: string | null; project?: { name: string; path?: string } },
) {
  const response = await request.post("/api/v1/interviews", { headers: AUTH, data: body });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as { interview: { id: string; provider: string | null }; url: string };
}

async function preparePortableRound(
  request: APIRequestContext,
  interviewId: string,
  body: Record<string, unknown>,
  idempotencyKey = randomUUID(),
) {
  const response = await request.post(`/api/v1/interviews/${encodeURIComponent(interviewId)}/publications/prepare`, {
    headers: { ...AUTH, "Idempotency-Key": idempotencyKey },
    data: body,
  });
  return { response, idempotencyKey };
}

async function commitPublication(request: APIRequestContext, publicationId: string, idempotencyKey: string) {
  return request.post(`/api/v1/publications/${publicationId}/commit`, {
    headers: { ...AUTH, "Idempotency-Key": idempotencyKey },
    data: {},
  });
}

async function publishPortableRound(
  request: APIRequestContext,
  interviewId: string,
  body: Record<string, unknown>,
  uploads: Record<string, { bytes: Buffer; contentType: string }> = {},
) {
  const { response: prepResp, idempotencyKey } = await preparePortableRound(request, interviewId, body);
  expect(prepResp.ok(), await prepResp.text()).toBeTruthy();
  const prepared = (await prepResp.json()) as {
    publication: { id: string };
    upload_targets: Array<{ reference: string; signed_url: string }>;
  };
  for (const target of prepared.upload_targets) {
    const file = uploads[target.reference];
    expect(file, `Missing upload fixture for ${target.reference}`).toBeTruthy();
    const put = await request.put(target.signed_url, {
      headers: { "Content-Type": file!.contentType, "x-upsert": "false" },
      data: file!.bytes,
    });
    expect(put.ok(), await put.text()).toBeTruthy();
  }
  const commitResp = await commitPublication(request, prepared.publication.id, idempotencyKey);
  expect(commitResp.ok(), await commitResp.text()).toBeTruthy();
  return (await commitResp.json()) as {
    interview_id: string;
    round_id: string;
    round_number: number;
    provider: string | null;
    url: string;
  };
}

test("portable submit flow on desktop and mobile: preview/copy stay pending, submit works offline, reload persists, edits do not mutate pinned version, confirmed resubmit & historical read-only", async ({
  page,
  request,
}, testInfo) => {
  test.setTimeout(120_000);
  const projectName = `portable-flow-${randomUUID().slice(0, 8)}`;
  let interviewId = "";
  try {
    const created = await createInterview(request, {
      title: "Portable offline submission acceptance",
      provider: "antigravity",
      project: { name: projectName, path: `/repo/${projectName}` },
    });
    interviewId = created.interview.id;

    const round1 = await publishPortableRound(
      request,
      interviewId,
      {
        provider: "antigravity",
        schema_version: 1,
        payload: {
          questions: [
            {
              id: "Q1",
              question: "Choose durable submission transport",
              explanation_html:
                '<p>Review the diagram and image.</p><img src="assets/sample.png" alt="Sample artifact"><button type="button" class="demo-btn">Test interactive</button>' +
                diagramFigure("flow", "flowchart LR\n A[Phone] --&gt; B[Board]"),
              init_js:
                'root.querySelector(".demo-btn").onclick = (event) => { event.target.textContent = "Interactive works"; };',
              recommendation: "A",
              options: [
                { letter: "A", label: "Durable board submissions", detail: "Works even when no agent is online" },
                { letter: "B", label: "Terminal relay only", detail: "Requires a live local session" },
              ],
            },
            {
              id: "Q2",
              question: "Leave unanswered to verify partial answers",
              explanation_html: "<p>This question remains open in round 1.</p>",
              recommendation: "A",
              options: [
                { letter: "A", label: "Defer", detail: "Keep open" },
                { letter: "B", label: "Decide now", detail: "Answer immediately" },
              ],
            },
          ],
        },
        assets: [
          {
            reference: "assets/sample.png",
            media_type: "image/png",
            byte_size: TINY_PNG.length,
            sha256: TINY_PNG_SHA256,
          },
        ],
      },
      { "assets/sample.png": { bytes: TINY_PNG, contentType: "image/png" } },
    );

    expect(round1.round_number).toBe(1);
    expect(round1.url).toContain(`/?interview=${interviewId}`);

    // Lightweight status poll while pending must be tiny and return pending.
    const pendingStatusResp = await request.get(`/api/v1/rounds/${round1.round_id}/status`, { headers: AUTH });
    expect(pendingStatusResp.ok()).toBeTruthy();
    expect((await pendingStatusResp.body()).byteLength).toBeLessThan(512);
    const pendingStatus = await pendingStatusResp.json();
    expect(pendingStatus.state).toBe("pending");
    expect(pendingStatus.submission_version).toBe(0);
    expect(pendingStatus.submission_id).toBeNull();

    await authenticateBrowser(page, request);
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto(`/?interview=${encodeURIComponent(interviewId)}`);

    const card = page.locator("article.question:visible");
    await expect(card.getByRole("heading", { name: "Choose durable submission transport" })).toBeVisible();

    // Verify existing media interactions (image, interactive init_js, editable diagram) still work.
    await expect(card.locator('img[alt="Sample artifact"]')).toBeVisible();
    await card.getByRole("button", { name: "Test interactive", exact: true }).click();
    await expect(card.getByRole("button", { name: "Interactive works", exact: true })).toBeVisible();

    const flow = card.locator('[data-diagram-editor="flow"]');
    await expect(flow.locator("canvas").first()).toBeVisible({ timeout: 30_000 });

    const scenes = async () =>
      (await (await request.get(`/api/v1/rounds/${round1.round_id}/scenes`, { headers: AUTH })).json()).scenes;
    await expect.poll(async () => (await scenes()).length).toBe(1);
    const originalScene = (await scenes())[0];

    // Edit diagram, answer Q1 partially (leave Q2 unanswered), add Notes.
    const selectAll = async (editor: Locator) => {
      await editor.locator(".excalidraw").click({ position: { x: 12, y: 180 } });
      await page.keyboard.press("ControlOrMeta+a");
    };
    await flow.getByRole("button", { name: "Edit diagram", exact: true }).click();
    await selectAll(flow);
    await page.keyboard.press("ArrowRight");
    await expect.poll(async () => (await scenes())[0].revision).not.toBe(originalScene.revision);
    await flow.getByRole("button", { name: "Done editing", exact: true }).click();

    await card.getByRole("radio").first().check();
    await card.getByRole("textbox", { name: "Add context or write your own answer" }).fill("Ship durable submissions.");
    await card.getByRole("button", { name: "Notes", exact: true }).click();
    await card
      .getByRole("textbox", { name: "Additional notes", exact: true })
      .fill("Partial answers only; Q2 stays open.");

    // Preview with changed diagram, copy, close, reload: independent client MUST still see pending!
    await card.getByRole("button", { name: "Review prompt", exact: true }).click();
    const review = page.getByRole("dialog", { name: "Prompt review" });
    await expect(review).toBeVisible();
    await expect(review.locator('img[src="/antigravity.svg"]')).toBeVisible();
    await review.getByRole("button", { name: "Copy prompt", exact: true }).click();
    await expect(review.getByRole("button", { name: "Prompt copied", exact: true })).toBeVisible();
    await review.getByRole("button", { name: "Back to questions", exact: true }).last().click();
    await expect(review).toHaveCount(0);

    await page.reload();
    await expect(card.getByRole("heading", { name: "Choose durable submission transport" })).toBeVisible();

    const stillPending = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/status`, { headers: AUTH })
    ).json();
    expect(stillPending.state).toBe("pending");
    expect(stillPending.submission_version).toBe(0);

    // Explicit submission with ZERO agent presence.
    await card.getByRole("button", { name: "Review prompt", exact: true }).click();
    await expect(review).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`review-before-submit-${testInfo.project.name}.png`) });
    const submitBtn = review.getByRole("button", { name: "Submit answers", exact: true });
    await expect(submitBtn).toBeEnabled();
    await submitBtn.click();
    await expect(review.getByRole("status")).toContainText("Saved on board (v1)");
    await page.screenshot({ path: testInfo.outputPath(`review-after-submit-${testInfo.project.name}.png`) });

    await review.getByRole("button", { name: "Back to questions", exact: true }).last().click();
    await expect(card.getByText("Submitted v1", { exact: true })).toBeVisible();

    // Durable confirmation survives full page reload.
    await page.reload();
    await expect(card.getByText("Submitted v1", { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`board-submitted-${testInfo.project.name}.png`) });

    // Independent client reads status and repeated reads return exact v1 + pinned diagram PNG.
    const submittedStatus = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/status`, { headers: AUTH })
    ).json();
    expect(submittedStatus.state).toBe("submitted");
    expect(submittedStatus.submission_version).toBe(1);
    expect(submittedStatus.submission_id).toBeTruthy();

    const read1 = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/latest`, { headers: AUTH })
    ).json();
    const read2 = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/1`, { headers: AUTH })
    ).json();
    expect(read2.submission).toEqual(read1.submission);
    expect(read1.submission.version).toBe(1);
    expect(read1.submission.unanswered_question_ids).toEqual(["Q2"]);
    expect(read1.submission.notes).toBe("Partial answers only; Q2 stays open.");
    expect(read1.submission.answers).toHaveLength(1);
    expect(read1.submission.answers[0].question_id).toBe("Q1");
    expect(read1.submission.answers[0].selected_option).toBe("A");
    expect(read1.submission.answers[0].selected_label).toBe("Durable board submissions");
    expect(read1.submission.images).toHaveLength(1);
    const v1Image = read1.submission.images[0];
    const v1PngResp = await request.get(v1Image.url, { headers: AUTH });
    expect(v1PngResp.status()).toBe(200);
    const v1PngBytes = await v1PngResp.body();
    expect(createHash("sha256").update(v1PngBytes).digest("hex")).toBe(v1Image.sha256);

    // Edit Q1 AND edit the diagram WITHOUT resubmitting: v1 must stay untouched!
    await card.getByRole("radio").nth(1).check();
    await card
      .getByRole("textbox", { name: "Add context or write your own answer" })
      .fill("Edited without resubmitting.");
    await flow.getByRole("button", { name: "Edit diagram", exact: true }).click();
    await selectAll(flow);
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect.poll(async () => (await scenes())[0].revision).not.toBe(v1Image.scene_revision);
    await flow.getByRole("button", { name: "Done editing", exact: true }).click();

    await page.reload();
    await expect(card.getByRole("radio").nth(1)).toBeChecked();
    const afterUnpublishedEdit = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/status`, { headers: AUTH })
    ).json();
    expect(afterUnpublishedEdit.submission_version).toBe(1);
    const v1StillExact = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/1`, { headers: AUTH })
    ).json();
    expect(v1StillExact.submission.prompt).toBe(read1.submission.prompt);
    expect(await (await request.get(v1Image.url, { headers: AUTH })).body()).toEqual(v1PngBytes);

    // Confirmed resubmission creates v2 while preserving v1 and its pinned PNG immutably.
    await card.getByRole("button", { name: "Review prompt", exact: true }).click();
    await expect(review).toBeVisible();
    await review.getByRole("button", { name: "Resubmit answers", exact: true }).click();
    const confirmDialog = page.getByRole("alertdialog");
    await expect(confirmDialog).toBeVisible();
    await confirmDialog.getByRole("button", { name: "Submit revision", exact: true }).click();
    await expect(review.getByRole("status")).toContainText("Saved on board (v2)");
    await review.getByRole("button", { name: "Back to questions", exact: true }).last().click();

    const v2 = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/latest`, { headers: AUTH })
    ).json();
    expect(v2.submission.version).toBe(2);
    expect(v2.submission.answers[0].selected_option).toBe("B");
    expect(v2.submission.images[0].asset_id).not.toBe(v1Image.asset_id);
    // v1 still returns the exact earlier prompt and pinned PNG bytes.
    const v1AfterV2 = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/1`, { headers: AUTH })
    ).json();
    expect(v1AfterV2.submission.prompt).toBe(read1.submission.prompt);
    expect(v1AfterV2.submission.images[0].asset_id).toBe(v1Image.asset_id);
    expect(await (await request.get(v1Image.url, { headers: AUTH })).body()).toEqual(v1PngBytes);

    // Advance to Round 2 and verify Round 1 is strictly read-only.
    const round2 = await publishPortableRound(request, interviewId, {
      expected_round_id: round1.round_id,
      expected_submission_version: 2,
      schema_version: 1,
      payload: {
        questions: [
          {
            id: "Q3",
            question: "Round 2 follow-up",
            explanation_html: "<p>Follow-up after v2.</p>",
            recommendation: "A",
            options: [{ letter: "A", label: "Proceed", detail: "Continue" }],
          },
        ],
      },
    });
    expect(round2.round_number).toBe(2);

    const frozenSubmit = await request.post(`/api/v1/rounds/${round1.round_id}/submissions`, {
      headers: { ...AUTH, "Idempotency-Key": randomUUID() },
      data: { expected_prompt: v2.submission.prompt, expected_diagram_revisions: v2.submission.diagram_revisions },
    });
    expect(frozenSubmit.status()).toBe(409);
    expect((await frozenSubmit.json()).error.code).toBe("stale_round");

    await page.reload();
    const historicalCard = page.locator(".round-card").first();
    await expect(historicalCard.getByRole("radio").first()).toBeDisabled();
    await historicalCard.getByRole("button", { name: "Review prompt", exact: true }).click();
    await expect(review).toBeVisible();
    await expect(review.getByRole("button", { name: /Submit answers|Resubmit answers/ })).toBeDisabled();
    await expect(review.getByRole("button", { name: "Copy prompt", exact: true })).toBeEnabled();
  } finally {
    if (interviewId) await request.delete(`/api/v1/interviews/${interviewId}`, { headers: AUTH });
  }
});

test("two tabs stale review, transient lost-response retry, and rapid double-click idempotency", async ({
  page,
  context,
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "Multi-tab race behavior is viewport independent");
  let interviewId = "";
  const tabB = await context.newPage();
  try {
    const created = await createInterview(request, { title: "Stale review & retry acceptance" });
    interviewId = created.interview.id;
    const round1 = await publishPortableRound(request, interviewId, {
      schema_version: 1,
      payload: {
        questions: [
          {
            id: "Q1",
            question: "Pick a branch",
            explanation_html: "<p>Select A or B.</p>",
            recommendation: "A",
            options: [
              { letter: "A", label: "Alpha", detail: "First branch" },
              { letter: "B", label: "Beta", detail: "Second branch" },
            ],
          },
        ],
      },
    });

    await authenticateBrowser(page, request);
    await page.goto(`/?interview=${encodeURIComponent(interviewId)}`);
    await tabB.goto(`/?interview=${encodeURIComponent(interviewId)}`);

    const cardA = page.locator("article.question:visible");
    const cardB = tabB.locator("article.question:visible");
    await expect(cardA.getByRole("heading", { name: "Pick a branch" })).toBeVisible();
    await expect(cardB.getByRole("heading", { name: "Pick a branch" })).toBeVisible();

    // Tab A selects A and opens Review prompt.
    await cardA.getByRole("radio").first().check();
    await cardA.getByRole("button", { name: "Review prompt", exact: true }).click();
    const reviewA = page.getByRole("dialog", { name: "Prompt review" });
    await expect(reviewA.locator("pre")).toContainText("Q1: A.");

    // Tab B changes Q1 to B and saves to the real database.
    await cardB.getByRole("radio").nth(1).check();
    await expect
      .poll(async () => {
        const { round } = await (await request.get(`/api/v1/rounds/${round1.round_id}`, { headers: AUTH })).json();
        return round.answers.find((a: { question_id: string }) => a.question_id === "Q1")?.selected_option;
      })
      .toBe("B");

    // Tab A submits its stale review -> rejected with stale_prompt, shows Refresh review, disables Submit!
    await reviewA.getByRole("button", { name: "Submit answers", exact: true }).click();
    await expect(reviewA.getByRole("alert")).toContainText("changed since you opened review");
    const refreshBtn = reviewA.getByRole("button", { name: "Refresh review", exact: true });
    await expect(refreshBtn).toBeVisible();
    await expect(reviewA.getByRole("button", { name: "Submit answers", exact: true })).toBeDisabled();

    // Refresh review brings in Tab B's change and re-enables Submit.
    await refreshBtn.click();
    await expect(reviewA.locator("pre")).toContainText("Q1: B.");
    await expect(reviewA.getByRole("button", { name: "Submit answers", exact: true })).toBeEnabled();

    // Lost successful response: let the first POST succeed on the REAL server, then return 503 to the browser!
    let droppedOnce = false;
    await page.route(`**/api/v1/rounds/${round1.round_id}/submissions`, async (route) => {
      if (route.request().method() === "POST" && !droppedOnce) {
        droppedOnce = true;
        const real = await route.fetch();
        expect(real.status()).toBe(201);
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ error: { code: "submission_unavailable", message: "Simulated lost response." } }),
        });
      }
      return route.continue();
    });

    await reviewA.getByRole("button", { name: "Submit answers", exact: true }).click();
    await expect(reviewA.getByRole("alert")).toContainText("Simulated lost response.");
    // Transient failure is clearly distinct from stale review (no Refresh review button, Submit stays enabled).
    await expect(reviewA.getByRole("button", { name: "Refresh review", exact: true })).toHaveCount(0);
    await expect(reviewA.getByRole("button", { name: "Submit answers", exact: true })).toBeEnabled();

    // Retrying reuses the SAME Idempotency-Key -> returns v1 (created: false), NO extra version!
    await reviewA.getByRole("button", { name: "Submit answers", exact: true }).click();
    await expect(reviewA.getByRole("status")).toContainText("Saved on board (v1)");
    const subsAfterRetry = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions`, { headers: AUTH })
    ).json();
    expect(subsAfterRetry.submissions).toHaveLength(1);
    expect(subsAfterRetry.latest_submission_version).toBe(1);

    // Rapid double-click on confirmed resubmission creates only ONE v2.
    await reviewA.getByRole("button", { name: "Resubmit answers", exact: true }).click();
    const confirmBtn = page.getByRole("alertdialog").getByRole("button", { name: "Submit revision", exact: true });
    await confirmBtn.dblclick();
    await expect(reviewA.getByRole("status")).toContainText("Saved on board (v2)");
    const subsAfterDblClick = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions`, { headers: AUTH })
    ).json();
    expect(subsAfterDblClick.submissions).toHaveLength(2);
  } finally {
    await tabB.close();
    if (interviewId) await request.delete(`/api/v1/interviews/${interviewId}`, { headers: AUTH });
  }
});

test("database transaction concurrency: corrected feedback rejects stale prepared commit, and competing publishers produce exactly one successor", async ({
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "Concurrency transaction behavior is viewport independent");
  let interviewId = "";
  try {
    const created = await createInterview(request, {
      title: "Concurrency & transaction acceptance",
      provider: "antigravity",
    });
    interviewId = created.interview.id;

    const roundPayload = (label: string) => ({
      questions: [
        {
          id: "Q1",
          question: `Decision for ${label}`,
          explanation_html: `<p>${label}</p>`,
          recommendation: "A",
          options: [
            { letter: "A", label: "Option A", detail: "First choice" },
            { letter: "B", label: "Option B", detail: "Second choice" },
          ],
        },
      ],
    });

    const round1 = await publishPortableRound(request, interviewId, {
      schema_version: 1,
      payload: roundPayload("Round 1"),
    });

    // Submit v1 on Round 1.
    expect(
      (
        await request.put(`/api/v1/rounds/${round1.round_id}/answers/Q1`, {
          headers: AUTH,
          data: { selected_option: "A", note: "Initial answer", state: "queued" },
        })
      ).ok(),
    ).toBeTruthy();
    const preview1 = await (
      await request.post(`/api/v1/rounds/${round1.round_id}/prompt-preview`, { headers: AUTH, data: {} })
    ).json();
    const sub1Resp = await request.post(`/api/v1/rounds/${round1.round_id}/submissions`, {
      headers: { ...AUTH, "Idempotency-Key": randomUUID() },
      data: { expected_prompt: preview1.prompt, expected_diagram_revisions: preview1.diagram_revisions },
    });
    expect(sub1Resp.status()).toBe(201);
    const sub1 = (await sub1Resp.json()).submission;
    expect(sub1.version).toBe(1);

    // Agent prepares Round 2 bound to (R1, v1).
    const stalePrep = await preparePortableRound(request, interviewId, {
      expected_round_id: round1.round_id,
      expected_submission_version: 1,
      schema_version: 1,
      payload: roundPayload("Round 2 based on v1"),
    });
    expect(stalePrep.response.ok()).toBeTruthy();
    const stalePubId = (await stalePrep.response.json()).publication.id as string;

    // Developer edits Q1 and submits v2 BEFORE agent commits!
    expect(
      (
        await request.put(`/api/v1/rounds/${round1.round_id}/answers/Q1`, {
          headers: AUTH,
          data: { selected_option: "B", note: "Corrected answer", state: "queued" },
        })
      ).ok(),
    ).toBeTruthy();
    const preview2 = await (
      await request.post(`/api/v1/rounds/${round1.round_id}/prompt-preview`, { headers: AUTH, data: {} })
    ).json();
    const sub2Resp = await request.post(`/api/v1/rounds/${round1.round_id}/submissions`, {
      headers: { ...AUTH, "Idempotency-Key": randomUUID() },
      data: { expected_prompt: preview2.prompt, expected_diagram_revisions: preview2.diagram_revisions },
    });
    expect(sub2Resp.status()).toBe(201);
    expect((await sub2Resp.json()).submission.version).toBe(2);

    // Stale prepared commit MUST be rejected atomically!
    const rejectedCommit = await commitPublication(request, stalePubId, stalePrep.idempotencyKey);
    expect(rejectedCommit.status()).toBe(409);
    const rejectedBody = await rejectedCommit.json();
    expect(rejectedBody.error.code).toBe("stale_submission_version");
    expect(rejectedBody.error.details.latest_submission_version).toBe(2);
    expect(rejectedBody.error.details.active_round_id).toBe(round1.round_id);

    // Agent reads v2 and publishes Round 2 bound to (R1, v2) -> succeeds!
    const round2 = await publishPortableRound(request, interviewId, {
      expected_round_id: round1.round_id,
      expected_submission_version: 2,
      schema_version: 1,
      payload: roundPayload("Round 2 based on v2"),
    });
    expect(round2.round_number).toBe(2);

    // Submit v1 on Round 2.
    expect(
      (
        await request.put(`/api/v1/rounds/${round2.round_id}/answers/Q1`, {
          headers: AUTH,
          data: { selected_option: "A", note: "Ready for round 3", state: "queued" },
        })
      ).ok(),
    ).toBeTruthy();
    const r2Preview = await (
      await request.post(`/api/v1/rounds/${round2.round_id}/prompt-preview`, { headers: AUTH, data: {} })
    ).json();
    expect(
      (
        await request.post(`/api/v1/rounds/${round2.round_id}/submissions`, {
          headers: { ...AUTH, "Idempotency-Key": randomUUID() },
          data: { expected_prompt: r2Preview.prompt, expected_diagram_revisions: r2Preview.diagram_revisions },
        })
      ).status(),
    ).toBe(201);

    // Competing publishers prepare two different Round 3 publications against (R2, v1).
    const prepA = await preparePortableRound(request, interviewId, {
      expected_round_id: round2.round_id,
      expected_submission_version: 1,
      schema_version: 1,
      payload: roundPayload("Competing Publisher A"),
    });
    const prepB = await preparePortableRound(request, interviewId, {
      expected_round_id: round2.round_id,
      expected_submission_version: 1,
      schema_version: 1,
      payload: roundPayload("Competing Publisher B"),
    });
    expect(prepA.response.ok()).toBeTruthy();
    expect(prepB.response.ok()).toBeTruthy();
    const pubA = (await prepA.response.json()).publication.id as string;
    const pubB = (await prepB.response.json()).publication.id as string;

    // Commit concurrently against real Postgres!
    const [resA, resB] = await Promise.all([
      commitPublication(request, pubA, prepA.idempotencyKey),
      commitPublication(request, pubB, prepB.idempotencyKey),
    ]);
    const results = [
      { pubId: pubA, key: prepA.idempotencyKey, status: resA.status(), body: await resA.json() },
      { pubId: pubB, key: prepB.idempotencyKey, status: resB.status(), body: await resB.json() },
    ];
    expect(results.map((r) => r.status).sort()).toEqual([200, 409]);

    const winner = results.find((r) => r.status === 200)!;
    const loser = results.find((r) => r.status === 409)!;
    expect(winner.body.round_number).toBe(3);
    expect(loser.body.error.code).toBe("stale_predecessor");

    // Retrying the winner returns the exact same Round 3 result; retrying the loser still fails!
    const winnerRetry = await commitPublication(request, winner.pubId, winner.key);
    expect(winnerRetry.status()).toBe(200);
    expect((await winnerRetry.json()).round_id).toBe(winner.body.round_id);

    const loserRetry = await commitPublication(request, loser.pubId, loser.key);
    expect(loserRetry.status()).toBe(409);
    expect((await loserRetry.json()).error.code).toBe("stale_predecessor");

    // Verify Round 2 status now reports superseded pointing to Round 3.
    const r2Status = await (await request.get(`/api/v1/rounds/${round2.round_id}/status`, { headers: AUTH })).json();
    expect(r2Status.state).toBe("superseded");
    expect(r2Status.active_round_id).toBe(winner.body.round_id);
    expect(r2Status.active_round_number).toBe(3);

    const interviewDetail = await (await request.get(`/api/v1/interviews/${interviewId}`, { headers: AUTH })).json();
    expect(interviewDetail.rounds).toHaveLength(3);
  } finally {
    if (interviewId) await request.delete(`/api/v1/interviews/${interviewId}`, { headers: AUTH });
  }
});

test("unknown and missing providers, project isolation, discovery, history recovery, finish/restore, and auth enforcement", async ({
  page,
  request,
  playwright,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "Discovery and auth tests are viewport independent");
  const project = `iso-proj-${randomUUID().slice(0, 8)}`;
  const ids: string[] = [];
  const anonymous = await playwright.request.newContext({ baseURL: testInfo.project.use.baseURL });
  try {
    // Unknown provider and missing provider must never gate access.
    const unknown = await createInterview(request, {
      title: "Unknown provider interview",
      provider: "custom-future-cli",
      project: { name: project, path: `/work/${project}` },
    });
    ids.push(unknown.interview.id);
    const missing = await createInterview(request, {
      title: "Providerless interview",
      provider: null,
      project: { name: project, path: `/work/${project}` },
    });
    ids.push(missing.interview.id);

    const uRound = await publishPortableRound(request, unknown.interview.id, {
      provider: "custom-future-cli",
      schema_version: 1,
      payload: {
        questions: [
          {
            id: "Q1",
            question: "Pick storage layout",
            explanation_html: "<p>Compare layouts.</p>",
            recommendation: "A",
            options: [
              { letter: "A", label: "Per-interview directory", detail: "Isolated local workspace" },
              { letter: "B", label: "Shared flat folder", detail: "Single folder" },
            ],
          },
        ],
      },
    });
    const mRound = await publishPortableRound(request, missing.interview.id, {
      schema_version: 1,
      payload: {
        questions: [
          {
            id: "Q1",
            question: "Independent interview in same project",
            explanation_html: "<p>Isolated.</p>",
            recommendation: "A",
            options: [{ letter: "A", label: "Keep isolated", detail: "Separate ID" }],
          },
        ],
      },
    });

    // Submit answer on unknown-provider interview and verify history recovery.
    expect(
      (
        await request.put(`/api/v1/rounds/${uRound.round_id}/answers/Q1`, {
          headers: AUTH,
          data: { selected_option: "A", note: "Keep per interview", state: "queued" },
        })
      ).ok(),
    ).toBeTruthy();
    const preview = await (
      await request.post(`/api/v1/rounds/${uRound.round_id}/prompt-preview`, { headers: AUTH, data: {} })
    ).json();
    expect(
      (
        await request.post(`/api/v1/rounds/${uRound.round_id}/submissions`, {
          headers: { ...AUTH, "Idempotency-Key": randomUUID() },
          data: { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
        })
      ).status(),
    ).toBe(201);

    // Unauthorized reads and writes fail with 401.
    for (const check of [
      () => anonymous.get("/api/v1/interviews"),
      () => anonymous.post("/api/v1/interviews", { data: { title: "Denied" } }),
      () => anonymous.get(`/api/v1/interviews/${unknown.interview.id}`),
      () => anonymous.get(`/api/v1/interviews/${unknown.interview.id}/history`),
      () => anonymous.delete(`/api/v1/interviews/${unknown.interview.id}`),
      () => anonymous.get(`/api/v1/rounds/${uRound.round_id}/status`),
      () => anonymous.get(`/api/v1/rounds/${uRound.round_id}/submissions`),
      () =>
        anonymous.post(`/api/v1/rounds/${uRound.round_id}/submissions`, {
          headers: { "Idempotency-Key": randomUUID() },
          data: { expected_prompt: preview.prompt },
        }),
    ]) {
      expect((await check()).status()).toBe(401);
    }

    // Discovery lists both isolated interviews in the same project with accurate states.
    const listed = await (
      await request.get(`/api/v1/interviews?project=${encodeURIComponent(project)}`, { headers: AUTH })
    ).json();
    expect(listed.interviews).toHaveLength(2);
    const foundUnknown = listed.interviews.find((item: { id: string }) => item.id === unknown.interview.id);
    const foundMissing = listed.interviews.find((item: { id: string }) => item.id === missing.interview.id);
    expect(foundUnknown.state).toBe("submitted");
    expect(foundUnknown.provider).toBe("custom-future-cli");
    expect(foundMissing.state).toBe("awaiting_answers");
    expect(foundMissing.provider).toBeNull();

    // History recovers questions, options, chosen label/detail, and notes without local state.
    const history = await (
      await request.get(`/api/v1/interviews/${unknown.interview.id}/history`, { headers: AUTH })
    ).json();
    expect(history.rounds).toHaveLength(1);
    expect(history.rounds[0].questions[0].question).toBe("Pick storage layout");
    expect(history.rounds[0].latest_submission.answers[0].selected_label).toBe("Per-interview directory");
    expect(history.rounds[0].latest_submission.answers[0].selected_detail).toBe("Isolated local workspace");
    expect(history.rounds[0].latest_submission.answers[0].note).toBe("Keep per interview");

    // Finish & restore lifecycle works and is visible on round status.
    expect(
      (await request.post(`/api/v1/interviews/${missing.interview.id}/finish`, { headers: AUTH, data: {} })).ok(),
    ).toBeTruthy();
    const finishedStatus = await (
      await request.get(`/api/v1/rounds/${mRound.round_id}/status`, { headers: AUTH })
    ).json();
    expect(finishedStatus.state).toBe("finished");
    expect(finishedStatus.finished).toBe(true);
    expect(
      (await request.post(`/api/v1/interviews/${missing.interview.id}/restore`, { headers: AUTH, data: {} })).ok(),
    ).toBeTruthy();
    const restoredStatus = await (
      await request.get(`/api/v1/rounds/${mRound.round_id}/status`, { headers: AUTH })
    ).json();
    expect(restoredStatus.state).toBe("pending");
    expect(restoredStatus.finished).toBe(false);

    // Browser renders generic fallback icon cleanly for both unknown and missing providers.
    await authenticateBrowser(page, request);
    await page.goto(`/?interview=${encodeURIComponent(missing.interview.id)}`);
    await expect(page.getByRole("heading", { name: "Independent interview in same project" })).toBeVisible();
    await expect(page.locator('img[src="/provider-generic.svg"]').first()).toBeVisible();

    // Retired relay, delivery, presence, and legacy publication endpoints are gone (404).
    for (const retired of [
      () => request.post("/api/v1/aboard/sync", { headers: AUTH, data: {} }),
      () => request.post("/api/v1/pi/sync", { headers: AUTH, data: {} }),
      () => request.post("/api/v1/publications/prepare", { headers: AUTH, data: {} }),
      () => request.post(`/api/v1/prompt-snapshots/${randomUUID()}/deliveries`, { headers: AUTH, data: {} }),
      () => request.get(`/api/v1/deliveries/${randomUUID()}`, { headers: AUTH }),
    ]) {
      expect((await retired()).status()).toBe(404);
    }
  } finally {
    await anonymous.dispose();
    for (const id of ids) {
      await request.delete(`/api/v1/interviews/${id}`, { headers: AUTH });
    }
  }
});

test("diagram-feedback-only submission keeps selected_label null and leaves question in unanswered_question_ids", async ({
  request,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "API enrichment check is viewport independent");
  const created = await createInterview(request, {
    title: "Diagram-only feedback check",
    provider: "antigravity",
  });
  const interviewId = created.interview.id;
  try {
    const round1 = await publishPortableRound(request, interviewId, {
      provider: "antigravity",
      schema_version: 1,
      payload: {
        questions: [
          {
            id: "Q1",
            question: "Review diagram without selecting an option",
            explanation_html: diagramFigure("flow", "flowchart LR\n A[Start] --&gt; B[End]"),
            recommendation: "A",
            options: [
              { letter: "A", label: "Keep", detail: "Keep it" },
              { letter: "B", label: "Change", detail: "Change it" },
            ],
          },
        ],
      },
    });
    const baseline = {
      elements: [{ id: "node", type: "rectangle", x: 0, y: 0, width: 100, height: 50 }],
      appState: {},
      files: {},
    };
    const scene = structuredClone(baseline);
    scene.elements[0]!.x = 90;
    const saved = await (
      await request.put(`/api/v1/rounds/${round1.round_id}/scenes/Q1/flow`, {
        headers: AUTH,
        data: {
          source: "flowchart LR\n A[Start] --> B[End]",
          baseline,
          scene,
          imageFallback: false,
          expected_revision: null,
        },
      })
    ).json();
    const rgbaPng = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    );
    expect(
      (
        await request.post(`/api/v1/rounds/${round1.round_id}/scenes/Q1/flow/image`, {
          headers: AUTH,
          data: { revision: saved.revision, png: rgbaPng.toString("base64") },
        })
      ).ok(),
    ).toBeTruthy();

    const preview = await (
      await request.post(`/api/v1/rounds/${round1.round_id}/prompt-preview`, { headers: AUTH, data: {} })
    ).json();
    expect(
      (
        await request.post(`/api/v1/rounds/${round1.round_id}/submissions`, {
          headers: { ...AUTH, "Idempotency-Key": randomUUID() },
          data: { expected_prompt: preview.prompt, expected_diagram_revisions: preview.diagram_revisions },
        })
      ).status(),
    ).toBe(201);

    const fetched = await (
      await request.get(`/api/v1/rounds/${round1.round_id}/submissions/latest`, { headers: AUTH })
    ).json();
    expect(fetched.submission.answers).toHaveLength(1);
    expect(fetched.submission.answers[0].question_id).toBe("Q1");
    expect(fetched.submission.answers[0].selected_option).toBeNull();
    expect(fetched.submission.answers[0].selected_label).toBeNull();
    expect(fetched.submission.answers[0].diagram_feedback).toHaveLength(1);
    expect(fetched.submission.unanswered_question_ids).toEqual(["Q1"]);
  } finally {
    await request.delete(`/api/v1/interviews/${interviewId}`, { headers: AUTH });
  }
});
