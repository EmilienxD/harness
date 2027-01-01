import { createHash, randomUUID } from "node:crypto";
import { supabaseAdmin } from "@/integrations/supabase/client.server";
import {
  compilePrompt,
  NOTES_ID,
  portablePublicationSchema,
  type AnswerDraft,
  type RoundPayload,
  type SubmissionDiagramImage,
  type SubmittedAnswerEntry,
} from "@/lib/grill-contract";
import { parseInterviewReference } from "@/lib/grill-url";

import { extractAuthoredDiagrams } from "./grill-diagrams";
import { diagramChanged, summarizeDiagram } from "./diagram-feedback";
import type { DiagramScene } from "./diagram-scene";
import {
  roundHasUnsubmittedChanges,
  type ComparisonDraft,
  type ComparisonScene,
  type SubmissionComparisonSnapshot,
} from "./submission-status";

export { canonicalInterviewUrl, canonicalSessionUrl, DEFAULT_GRILL_URL, parseInterviewReference } from "./grill-url";
export const BUCKET = "grill-assets";
export const json = (body: unknown, status = 200, headers?: HeadersInit) => {
  const responseHeaders = new Headers(headers);
  if (!responseHeaders.has("Cache-Control")) responseHeaders.set("Cache-Control", "no-store");
  return Response.json(body, { status, headers: responseHeaders });
};
export const problem = (status: number, code: string, message: string, details?: unknown) =>
  json({ error: { code, message, ...(details === undefined ? {} : { details }) } }, status);

export async function readJson(request: Request): Promise<unknown> {
  try {
    return await request.json();
  } catch {
    return undefined;
  }
}

export function fingerprint(value: unknown): string {
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

export function validatePortablePublication(value: unknown) {
  return portablePublicationSchema.safeParse(value);
}

export type InterviewState = "finished" | "empty" | "submitted" | "awaiting_answers";

export function computeInterviewState(input: {
  finished_at: string | null;
  active_round_id: string | null;
  active_submission_version: number;
}): InterviewState {
  if (input.finished_at) return "finished";
  if (!input.active_round_id) return "empty";
  if (input.active_submission_version > 0) return "submitted";
  return "awaiting_answers";
}

export type SessionRow = {
  id: string;
  provider: string | null;
  provider_session_id: string | null;
  display_provider: string | null;
  display_title: string | null;
  project_name: string | null;
  project_path: string | null;
  created_at: string;
  last_activity_at: string;
  finished_at: string | null;
  expires_at: string | null;
};

export async function resolveInterviewRef(rawRef: string): Promise<SessionRow | null> {
  const parsed = parseInterviewReference(rawRef);
  if (!parsed) return null;
  if (parsed.kind === "interview") {
    const { data, error } = await supabaseAdmin.from("grill_sessions").select("*").eq("id", parsed.id).maybeSingle();
    return error || !data ? null : (data as SessionRow);
  }
  const { data, error } = await supabaseAdmin
    .from("grill_sessions")
    .select("*")
    .eq("provider", parsed.provider)
    .eq("provider_session_id", parsed.sessionId)
    .maybeSingle();
  return error || !data ? null : (data as SessionRow);
}

export async function loadSessionsUnsubmittedChanges(
  items: Array<{ roundId: string; submissionId: string }>,
): Promise<Map<string, boolean>> {
  const result = new Map<string, boolean>();
  if (!items.length) return result;
  const roundIds = [...new Set(items.map((item) => item.roundId))];
  const submissionIds = [...new Set(items.map((item) => item.submissionId))];
  const [subRes, draftRes, sceneRes] = await Promise.all([
    supabaseAdmin
      .from("grill_round_submissions")
      .select("id,round_id,answers,notes,images,source,created_at")
      .in("id", submissionIds),
    supabaseAdmin
      .from("grill_answer_drafts")
      .select("round_id,question_id,selected_option,note,state,updated_at")
      .in("round_id", roundIds),
    supabaseAdmin
      .from("grill_diagram_scenes")
      .select("round_id,question_id,diagram_id,revision,baseline,scene")
      .in("round_id", roundIds),
  ]);
  if (subRes.error || draftRes.error || sceneRes.error) return result;
  const submissionById = new Map(
    (subRes.data ?? []).map((row) => [row.id as string, row as unknown as SubmissionComparisonSnapshot]),
  );
  const draftsByRound = new Map<string, ComparisonDraft[]>();
  for (const row of draftRes.data ?? []) {
    const rid = row.round_id as string;
    const list = draftsByRound.get(rid) ?? [];
    list.push(row as unknown as ComparisonDraft);
    draftsByRound.set(rid, list);
  }
  const scenesByRound = new Map<string, ComparisonScene[]>();
  for (const row of sceneRes.data ?? []) {
    const rid = row.round_id as string;
    const list = scenesByRound.get(rid) ?? [];
    list.push(row as unknown as ComparisonScene);
    scenesByRound.set(rid, list);
  }
  for (const item of items) {
    const submission = submissionById.get(item.submissionId);
    if (!submission) {
      result.set(item.roundId, false);
      continue;
    }
    result.set(
      item.roundId,
      roundHasUnsubmittedChanges({
        submission,
        drafts: draftsByRound.get(item.roundId) ?? [],
        scenes: scenesByRound.get(item.roundId) ?? [],
      }),
    );
  }
  return result;
}

export async function loadRoundHasUnsubmittedChanges(
  roundId: string,
  submissionId: string | null | undefined,
  existingDrafts?: ComparisonDraft[],
  existingScenes?: ComparisonScene[],
): Promise<boolean> {
  if (!submissionId) return false;
  const [subRes, draftRes, sceneRes] = await Promise.all([
    supabaseAdmin
      .from("grill_round_submissions")
      .select("answers,notes,images,source,created_at")
      .eq("id", submissionId)
      .maybeSingle(),
    existingDrafts
      ? Promise.resolve({ data: existingDrafts, error: null })
      : supabaseAdmin
          .from("grill_answer_drafts")
          .select("question_id,selected_option,note,state,updated_at")
          .eq("round_id", roundId),
    existingScenes
      ? Promise.resolve({ data: existingScenes, error: null })
      : supabaseAdmin
          .from("grill_diagram_scenes")
          .select("question_id,diagram_id,revision,baseline,scene")
          .eq("round_id", roundId),
  ]);
  if (subRes.error || !subRes.data || draftRes.error || sceneRes.error) return false;
  return roundHasUnsubmittedChanges({
    submission: subRes.data as unknown as SubmissionComparisonSnapshot,
    drafts: (draftRes.data ?? []) as unknown as ComparisonDraft[],
    scenes: (sceneRes.data ?? []) as unknown as ComparisonScene[],
  });
}

export async function getRound(roundId: string, cachedContent = false) {
  const query = supabaseAdmin.from("grill_rounds");
  const { data: round, error } = cachedContent
    ? await query
        .select("id,status,latest_submission_id,latest_submission_version,latest_submitted_at")
        .eq("id", roundId)
        .maybeSingle()
    : await query.select("*").eq("id", roundId).maybeSingle();
  if (error || !round) return null;
  const [answerResult, assetResult] = await Promise.all([
    supabaseAdmin
      .from("grill_answer_drafts")
      .select("question_id,selected_option,note,state,updated_at,queued_at")
      .eq("round_id", roundId),
    cachedContent
      ? Promise.resolve({ data: undefined, error: null })
      : supabaseAdmin
          .from("grill_round_assets")
          .select("id,original_reference,media_type,byte_size,sha256")
          .eq("round_id", roundId),
  ]);
  if (answerResult.error || assetResult.error) throw new Error("Round updates could not be loaded. Retry shortly.");
  const answers = answerResult.data ?? [];
  const hasUnsubmittedChanges =
    round.status === "active" && round.latest_submission_id
      ? await loadRoundHasUnsubmittedChanges(roundId, round.latest_submission_id as string, answers)
      : false;
  return {
    ...round,
    answers,
    has_unsubmitted_changes: hasUnsubmittedChanges,
    ...(cachedContent ? {} : { assets: assetResult.data ?? [] }),
  };
}

export async function promptForRound(roundId: string) {
  const [
    { data: round, error },
    { data: answers },
    { data: scenes, error: sceneError },
    { data: images, error: imageError },
  ] = await Promise.all([
    supabaseAdmin
      .from("grill_rounds")
      .select("id,session_id,status,payload,latest_submission_id")
      .eq("id", roundId)
      .maybeSingle(),
    supabaseAdmin
      .from("grill_answer_drafts")
      .select("question_id,selected_option,note,state,updated_at")
      .eq("round_id", roundId),
    supabaseAdmin
      .from("grill_diagram_scenes")
      .select("question_id,diagram_id,scene,baseline,revision")
      .eq("round_id", roundId),
    supabaseAdmin
      .from("grill_round_assets")
      .select("id,question_id,diagram_id,scene_revision,sha256,byte_size,media_type")
      .eq("round_id", roundId)
      .not("scene_revision", "is", null),
  ]);
  if (error || !round) return null;
  if (sceneError || imageError) throw new Error("Saved diagram feedback could not be loaded. Retry review.");
  const payload = round.payload as RoundPayload;
  const typedAnswers = (answers ?? []) as AnswerDraft[];
  const queuedByQuestion = new Map(
    typedAnswers.filter((item) => item.state === "queued").map((item) => [item.question_id, item]),
  );
  const rawDrafts = typedAnswers
    .filter((item) => item.state === "queued")
    .sort((left, right) => (left.question_id < right.question_id ? -1 : left.question_id > right.question_id ? 1 : 0))
    .map((item) => ({
      question_id: item.question_id,
      selected_option: item.selected_option,
      note: item.note,
    }));

  const feedback: Record<string, string[]> = {};
  const diagramRevisions: Record<string, string> = {};
  const snapshotImages: Array<Omit<SubmissionDiagramImage, "summary">> = [];
  const submissionImages: SubmissionDiagramImage[] = [];
  const structuredAnswers: SubmittedAnswerEntry[] = [];
  const markerPrefix = randomUUID();
  let missingImages = false;
  for (const row of scenes ?? []) diagramRevisions[`${row.question_id}/${row.diagram_id}`] = row.revision;
  for (const question of payload.questions) {
    const diagrams = extractAuthoredDiagrams(question.explanation_html);
    const answer = queuedByQuestion.get(question.id);
    const changed = (scenes ?? []).some(
      (row) =>
        row.question_id === question.id && diagramChanged(row.baseline as DiagramScene, row.scene as DiagramScene),
    );
    if (!changed && !answer) continue;
    const questionDiagramFeedback: SubmittedAnswerEntry["diagram_feedback"] = [];
    feedback[question.id] = diagrams.flatMap((diagram) => {
      const row = (scenes ?? []).find((scene) => scene.question_id === question.id && scene.diagram_id === diagram.id);
      if (!row || !diagramChanged(row.baseline as DiagramScene, row.scene as DiagramScene)) return [];
      const summary = summarizeDiagram(row.baseline as DiagramScene, row.scene as DiagramScene);
      const asset = (images ?? []).find(
        (item) =>
          item.question_id === question.id && item.diagram_id === diagram.id && item.scene_revision === row.revision,
      );
      if (!asset) {
        missingImages = true;
        return `Diagram ${diagram.id}: ${summary}`;
      }
      const reference = asset.id;
      const baseImage = {
        asset_id: asset.id,
        question_id: question.id,
        diagram_id: diagram.id,
        scene_revision: row.revision,
        sha256: asset.sha256,
        byte_size: asset.byte_size,
        media_type: asset.media_type,
        reference,
      };
      snapshotImages.push(baseImage);
      submissionImages.push({ ...baseImage, summary });
      questionDiagramFeedback.push({
        diagram_id: diagram.id,
        summary,
        scene_revision: row.revision,
        asset_id: asset.id,
      });
      return `Diagram ${diagram.id}: ${summary}\n  Image: ${markerPrefix}:${snapshotImages.length - 1}:${markerPrefix}`;
    });
    const note = answer?.note?.trim() ?? "";
    if (answer?.selected_option || note || questionDiagramFeedback.length) {
      const chosenOption = answer?.selected_option
        ? question.options.find((option) => option.letter === answer.selected_option)
        : undefined;
      structuredAnswers.push({
        question_id: question.id,
        selected_option: answer?.selected_option ?? null,
        selected_label: chosenOption?.label ?? (answer ? "None of these" : null),
        note: note || null,
        diagram_feedback: questionDiagramFeedback,
      });
    }
  }
  if (snapshotImages.length > 20 || snapshotImages.reduce((sum, image) => sum + image.byte_size, 0) > 50 * 1024 * 1024)
    throw new Error(
      "Review supports at most 20 edited diagrams and 50 MiB of images per round. Split this round before continuing.",
    );
  let prompt = compilePrompt(payload, typedAnswers, feedback);
  for (const [index, image] of snapshotImages.entries()) {
    const marker = `${markerPrefix}:${index}:${markerPrefix}`;
    const start = prompt.indexOf(marker);
    if (start < 0) throw new Error("Image reference could not be prepared.");
    prompt = prompt.slice(0, start) + image.reference + prompt.slice(start + marker.length);
    image.reference_start = start;
    image.reference_end = start + image.reference.length;
    submissionImages[index]!.reference_start = start;
    submissionImages[index]!.reference_end = start + image.reference.length;
  }
  const notes = queuedByQuestion.get(NOTES_ID)?.note?.trim() || null;
  const hasUnsubmittedChanges =
    round.status === "active" && round.latest_submission_id
      ? await loadRoundHasUnsubmittedChanges(
          roundId,
          round.latest_submission_id as string,
          (answers ?? []) as ComparisonDraft[],
          (scenes ?? []) as unknown as ComparisonScene[],
        )
      : false;
  return {
    round,
    prompt,
    diagramRevisions,
    images: snapshotImages,
    submissionImages,
    structuredAnswers,
    notes,
    rawDrafts,
    missingImages,
    hasUnsubmittedChanges,
  };
}

export type SubmissionRow = {
  id: string;
  round_id: string;
  version: number;
  prompt: string;
  answers: SubmittedAnswerEntry[];
  notes: string | null;
  diagram_revisions: Record<string, string>;
  images: SubmissionDiagramImage[];
  source: "board" | "legacy-delivery";
  created_at: string;
};

export function enrichSubmission(submission: SubmissionRow, payload: RoundPayload) {
  const questionById = new Map(payload.questions.map((question) => [question.id, question]));
  const storedAnswers = Array.isArray(submission.answers) ? submission.answers : [];
  const answeredIds = new Set(
    storedAnswers
      .filter((entry) => Boolean(entry.selected_option) || Boolean(entry.note?.trim()))
      .map((entry) => entry.question_id),
  );
  const enrichedAnswers = storedAnswers.map((entry) => {
    const question = questionById.get(entry.question_id);
    const option = entry.selected_option
      ? question?.options.find((item) => item.letter === entry.selected_option)
      : undefined;
    return {
      question_id: entry.question_id,
      question: question?.question ?? null,
      recommendation: question?.recommendation ?? null,
      selected_option: entry.selected_option,
      selected_label:
        option?.label ?? entry.selected_label ?? (!entry.selected_option && entry.note ? "None of these" : null),
      selected_detail: option?.detail ?? null,
      note: entry.note,
      options: question?.options ?? [],
      diagram_feedback: (entry.diagram_feedback ?? []).map((item) => ({
        ...item,
        url: `/api/v1/assets/${item.asset_id}`,
      })),
    };
  });
  const unanswered_question_ids =
    submission.source === "board"
      ? payload.questions.filter((question) => !answeredIds.has(question.id)).map((question) => question.id)
      : [];
  const images = (Array.isArray(submission.images) ? submission.images : []).map((image) => ({
    ...image,
    url: `/api/v1/assets/${image.asset_id}`,
  }));
  return {
    id: submission.id,
    round_id: submission.round_id,
    version: submission.version,
    prompt: submission.prompt,
    answers: enrichedAnswers,
    unanswered_question_ids,
    notes: submission.notes ?? null,
    diagram_revisions: submission.diagram_revisions ?? {},
    images,
    source: submission.source,
    created_at: submission.created_at,
  };
}

export async function touchSession(sessionId: string): Promise<void> {
  const { error } = await supabaseAdmin.rpc("grill_touch_session", { target_session: sessionId });
  if (error) throw error;
}
