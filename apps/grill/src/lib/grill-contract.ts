import { z } from "zod";
import { extractAuthoredDiagrams } from "./grill-diagrams.ts";
import { localAssetReferences } from "./grill-media.ts";

export const SCHEMA_VERSION = 1 as const;
// Reserved draft identity for round-wide notes; generated question IDs are always Q<number>.
export const NOTES_ID = "Notes";
export const PROVIDERS = ["claude", "chatgpt", "pi"] as const;
export const MEDIA_TYPES = [
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
  "image/avif",
  "image/svg+xml",
  "video/mp4",
  "video/webm",
] as const;

export const optionSchema = z.object({
  letter: z.string().regex(/^[A-D]$/),
  label: z.string().trim().min(1),
  detail: z.string().trim().min(1),
});

export const questionSchema = z
  .object({
    id: z.string().regex(/^Q[1-9][0-9]*$/),
    question: z.string().trim().min(1),
    explanation_html: z.string().trim().min(1),
    recommendation: z.string().regex(/^[A-D]$/),
    init_js: z.string().optional(),
    options: z.array(optionSchema).min(1).max(4),
  })
  .superRefine((question, context) => {
    try {
      extractAuthoredDiagrams(question.explanation_html);
    } catch (error) {
      context.addIssue({ code: "custom", path: ["explanation_html"], message: (error as Error).message });
    }
    const letters = question.options.map((_option, index) => String.fromCharCode(65 + index));
    if (question.options.some((option, index) => option.letter !== letters[index])) {
      context.addIssue({ code: "custom", message: "Option letters must be consecutive from A" });
    }
    if (!question.options.some((option) => option.letter === question.recommendation)) {
      context.addIssue({ code: "custom", message: "Recommendation must name an available option" });
    }
  });

export const roundPayloadSchema = z
  .object({
    questions: z.array(questionSchema).min(1),
  })
  .superRefine((payload, context) => {
    const ids = payload.questions.map((question) => question.id);
    if (new Set(ids).size !== ids.length) context.addIssue({ code: "custom", message: "Question IDs must be unique" });
  });

export const MAX_IMAGE_BYTES = 6 * 1024 * 1024;
export const MAX_VIDEO_BYTES = 20 * 1024 * 1024;
export const MAX_ROUND_BYTES = 50 * 1024 * 1024;
export const MAX_ASSETS = 30;

export const assetManifestSchema = z
  .object({
    reference: z.string().min(1),
    media_type: z.enum(MEDIA_TYPES),
    byte_size: z.number().int().positive().max(MAX_VIDEO_BYTES),
    sha256: z.string().regex(/^[a-f0-9]{64}$/i),
  })
  .superRefine((asset, context) => {
    if (!asset.media_type.startsWith("video/") && asset.byte_size > MAX_IMAGE_BYTES) {
      context.addIssue({ code: "custom", path: ["byte_size"], message: "Images cannot exceed 6 MiB" });
    }
  });

function validateRoundAssets(
  publication: {
    payload: z.infer<typeof roundPayloadSchema>;
    assets: Array<z.infer<typeof assetManifestSchema>>;
  },
  context: z.RefinementCtx,
) {
  if (publication.assets.reduce((total, asset) => total + asset.byte_size, 0) > MAX_ROUND_BYTES) {
    context.addIssue({ code: "custom", message: "Round assets exceed 50 MiB" });
  }
  if (new Set(publication.assets.map((asset) => asset.reference)).size !== publication.assets.length) {
    context.addIssue({ code: "custom", message: "Asset references must be unique" });
  }
  const uploaded = new Set(publication.assets.map((asset) => asset.reference));
  for (const [index, question] of publication.payload.questions.entries()) {
    for (const reference of localAssetReferences(question.explanation_html)) {
      if (!uploaded.has(reference))
        context.addIssue({
          code: "custom",
          path: ["payload", "questions", index, "explanation_html"],
          message: `Missing asset manifest entry for ${reference}`,
        });
    }
  }
}

export const optionalProviderSchema = z
  .string()
  .trim()
  .max(100)
  .transform((value) => (value.length ? value : null))
  .nullable()
  .optional();

export const projectMetadataSchema = z.object({
  name: z.string().trim().min(1).max(200),
  path: z.string().trim().min(1).max(2_000).optional(),
});

export const createInterviewSchema = z.object({
  title: z.string().trim().max(200).optional().default(""),
  project: projectMetadataSchema.optional(),
  provider: optionalProviderSchema,
});

export const publicationSchema = z
  .object({
    provider: z.enum(PROVIDERS),
    session_id: z.string().min(1).max(512),
    title: z.string().max(200).optional().default(""),
    project: z
      .object({
        name: z.string().trim().min(1).max(200),
        path: z.string().trim().min(1).max(2_000),
      })
      .optional(),
    schema_version: z.literal(SCHEMA_VERSION),
    payload: roundPayloadSchema,
    assets: z.array(assetManifestSchema).max(MAX_ASSETS).default([]),
  })
  .superRefine(validateRoundAssets);

export const portablePublicationSchema = z
  .object({
    title: z.string().trim().max(200).optional().default(""),
    provider: optionalProviderSchema,
    project: projectMetadataSchema.optional(),
    expected_round_id: z.string().uuid().nullable().optional().default(null),
    expected_submission_version: z.number().int().positive().nullable().optional().default(null),
    schema_version: z.literal(SCHEMA_VERSION),
    payload: roundPayloadSchema,
    assets: z.array(assetManifestSchema).max(MAX_ASSETS).default([]),
  })
  .superRefine((publication, context) => {
    validateRoundAssets(publication, context);
    const hasRound = publication.expected_round_id !== null;
    const hasVersion = publication.expected_submission_version !== null;
    if (hasRound !== hasVersion) {
      context.addIssue({
        code: "custom",
        path: ["expected_submission_version"],
        message: "expected_round_id and expected_submission_version must both be null (round 1) or both be provided",
      });
    }
  });

export const submitRoundSchema = z.object({
  expected_prompt: z.string().min(1).max(100_000),
  expected_diagram_revisions: z.record(z.string()).optional().default({}),
  submission_key: z.string().trim().min(1).max(200).optional(),
});

export type RoundPayload = z.infer<typeof roundPayloadSchema>;
export type GrillQuestion = z.infer<typeof questionSchema>;
export type AnswerDraft = {
  question_id: string;
  selected_option: string | null;
  note: string | null;
  state: "draft" | "queued";
};

export type SubmissionDiagramImage = {
  asset_id: string;
  question_id: string;
  diagram_id: string;
  scene_revision: string;
  sha256: string;
  byte_size: number;
  media_type: string;
  reference: string;
  reference_start?: number;
  reference_end?: number;
  summary?: string;
};

export type SubmittedAnswerEntry = {
  question_id: string;
  selected_option: string | null;
  selected_label: string | null;
  note: string | null;
  diagram_feedback: Array<{
    diagram_id: string;
    summary: string;
    scene_revision: string;
    asset_id: string;
  }>;
};

export function compilePrompt(
  payload: RoundPayload,
  answers: readonly AnswerDraft[],
  diagramFeedback: Record<string, string[]> = {},
): string {
  const queued = new Map(
    answers.filter((answer) => answer.state === "queued").map((answer) => [answer.question_id, answer]),
  );
  // The agent still holds the round it authored, so the reply only needs the choice itself.
  const sections: string[] = [];
  for (const question of payload.questions) {
    const answer = queued.get(question.id);
    const feedback = diagramFeedback[question.id] ?? [];
    if (!answer && !feedback.length) continue;
    const note = answer?.note?.trim() ?? "";
    if (!answer?.selected_option && !note && !feedback.length) continue;
    const choice = answer ? (answer.selected_option ?? "None of these") : "Diagram feedback";
    sections.push(
      `${question.id}: ${choice}.${note ? ` ${note}` : ""}${feedback.length ? ` ${feedback.join(" ")}` : ""}`,
    );
  }
  const notes = queued.get(NOTES_ID)?.note?.trim();
  if (notes) sections.push(`Additional Notes: ${notes}`);
  // Flatten before review and snapshotting so copy and delivery use the same single line.
  return sections.map((section) => section.replace(/\s*[\r\n\u0085\u2028\u2029]+\s*/gu, " ")).join(" | ");
}
