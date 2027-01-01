import { diagramChanged } from "./diagram-feedback.ts";
import type { DiagramScene } from "./diagram-scene.ts";
import { NOTES_ID } from "./grill-contract.ts";

export type SubmissionComparisonSnapshot = {
  answers: Array<{ question_id: string; selected_option: string | null; note: string | null }>;
  notes: string | null;
  images: Array<{ question_id: string; diagram_id: string; scene_revision: string }>;
  source: "board" | "legacy-delivery";
  created_at: string;
};

export type ComparisonDraft = {
  question_id: string;
  selected_option: string | null;
  note: string | null;
  state: string;
  updated_at?: string | null;
};

export type ComparisonScene = {
  question_id: string;
  diagram_id: string;
  revision: string;
  baseline: DiagramScene;
  scene: DiagramScene;
};

function normalizedNote(value: string | null | undefined): string | null {
  const trimmed = value?.trim() ?? "";
  return trimmed.length ? trimmed : null;
}

export function roundHasUnsubmittedChanges(input: {
  submission: SubmissionComparisonSnapshot;
  drafts: ComparisonDraft[];
  scenes: ComparisonScene[];
}): boolean {
  const { submission, drafts, scenes } = input;

  const submittedDiagrams = new Map<string, string>();
  for (const image of Array.isArray(submission.images) ? submission.images : []) {
    submittedDiagrams.set(`${image.question_id}/${image.diagram_id}`, image.scene_revision);
  }
  const currentDiagrams = new Map<string, string>();
  for (const row of scenes) {
    if (diagramChanged(row.baseline, row.scene)) {
      currentDiagrams.set(`${row.question_id}/${row.diagram_id}`, row.revision);
    }
  }
  if (submittedDiagrams.size !== currentDiagrams.size) return true;
  for (const [key, revision] of submittedDiagrams) {
    if (currentDiagrams.get(key) !== revision) return true;
  }

  const queuedDrafts = drafts.filter((draft) => draft.state === "queued");
  if (submission.source === "legacy-delivery") {
    const submittedAt = Date.parse(submission.created_at);
    return queuedDrafts.some((draft) => {
      if (!draft.updated_at) return false;
      const updatedAt = Date.parse(draft.updated_at);
      return Number.isFinite(updatedAt) && Number.isFinite(submittedAt) && updatedAt > submittedAt;
    });
  }

  const submittedNotes = normalizedNote(submission.notes);
  const currentNotes = normalizedNote(queuedDrafts.find((draft) => draft.question_id === NOTES_ID)?.note);
  if (submittedNotes !== currentNotes) return true;

  const submittedAnswers = new Map<string, { selected_option: string | null; note: string | null }>();
  for (const entry of Array.isArray(submission.answers) ? submission.answers : []) {
    const selectedOption = entry.selected_option ?? null;
    const note = normalizedNote(entry.note);
    if (!selectedOption && !note) continue;
    submittedAnswers.set(entry.question_id, { selected_option: selectedOption, note });
  }

  const currentAnswers = new Map<string, { selected_option: string | null; note: string | null }>();
  for (const draft of queuedDrafts) {
    if (draft.question_id === NOTES_ID) continue;
    const selectedOption = draft.selected_option ?? null;
    const note = normalizedNote(draft.note);
    if (!selectedOption && !note) continue;
    currentAnswers.set(draft.question_id, { selected_option: selectedOption, note });
  }

  if (submittedAnswers.size !== currentAnswers.size) return true;
  for (const [questionId, expected] of submittedAnswers) {
    const actual = currentAnswers.get(questionId);
    if (!actual || actual.selected_option !== expected.selected_option || actual.note !== expected.note) return true;
  }
  return false;
}
