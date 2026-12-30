import { createHash, randomUUID } from "node:crypto";
import { supabaseAdmin } from "@/integrations/supabase/client.server";
import {
  compilePrompt,
  NOTES_ID,
  portablePublicationSchema,
  publicationSchema,
  type AnswerDraft,
  type RoundPayload,
  type SubmissionDiagramImage,
  type SubmittedAnswerEntry,
} from "@/lib/grill-contract";
import { parseInterviewReference } from "@/lib/grill-url";

import { extractAuthoredDiagrams } from "./grill-diagrams";
import { diagramChanged, summarizeDiagram } from "./diagram-feedback";
import type { DiagramScene } from "./diagram-scene";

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

export function validatePublication(value: unknown) {
  return publicationSchema.safeParse(value);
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

export async function getRound(roundId: string, cachedContent = false) {
  const query = supabaseAdmin.from("grill_rounds");
  const { data: round, error } = cachedContent
    ? await query
        .select("id,status,latest_submission_id,latest_submission_version,latest_submitted_at")
        .eq("id", roundId)
        .maybeSingle()
    : await query.select("*").eq("id", roundId).maybeSingle();
  if (error || !round) return null;
  const [answerResult, assetResult, snapshotResult] = await Promise.all([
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
    supabaseAdmin
      .from("grill_prompt_snapshots")
      .select("id,reason,grill_deliveries!inner(status)")
      .eq("round_id", roundId)
      .eq("grill_deliveries.status", "submitted-to-terminal")
      .limit(1, { referencedTable: "grill_deliveries" })
      .limit(1),
  ]);
  if (answerResult.error || assetResult.error || snapshotResult.error)
    throw new Error("Round updates could not be loaded. Retry shortly.");
  return {
    ...round,
    answers: answerResult.data ?? [],
    ...(cachedContent ? {} : { assets: assetResult.data ?? [] }),
    prompt_snapshots: snapshotResult.data ?? [],
  };
}

export async function promptForRound(roundId: string) {
  // Explicit review needs question source and saved diagram feedback. Keep those reads
  // separate from the board's lightweight answer and delivery updates.
  const [
    { data: round, error },
    { data: answers },
    { data: scenes, error: sceneError },
    { data: images, error: imageError },
  ] = await Promise.all([
    supabaseAdmin.from("grill_rounds").select("id,session_id,status,payload").eq("id", roundId).maybeSingle(),
    supabaseAdmin.from("grill_answer_drafts").select("question_id,selected_option,note,state").eq("round_id", roundId),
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
  const answeredIds = new Set(storedAnswers.map((entry) => entry.question_id));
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
      selected_label: option?.label ?? entry.selected_label ?? (entry.selected_option ? null : "None of these"),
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
