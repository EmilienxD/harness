import assert from "node:assert/strict";
import test from "node:test";
import type { DiagramScene } from "../src/lib/diagram-scene.ts";
import { roundHasUnsubmittedChanges } from "../src/lib/submission-status.ts";

function sceneWithText(text: string): DiagramScene {
  return {
    elements: [
      {
        id: "el-1",
        type: "text",
        x: 0,
        y: 0,
        width: 100,
        height: 20,
        angle: 0,
        strokeColor: "#000000",
        backgroundColor: "transparent",
        fillStyle: "solid",
        strokeWidth: 1,
        strokeStyle: "solid",
        roughness: 1,
        opacity: 100,
        groupIds: [],
        frameId: null,
        index: "a0",
        roundness: null,
        seed: 1,
        version: 1,
        versionNonce: 1,
        isDeleted: false,
        boundElements: null,
        updated: 1,
        link: null,
        locked: false,
        text,
        fontSize: 16,
        fontFamily: 1,
        textAlign: "left",
        verticalAlign: "top",
        containerId: null,
        originalText: text,
        autoResize: true,
        lineHeight: 1.25,
      } as unknown as DiagramScene["elements"][number],
    ],
    appState: {},
    files: {},
  };
}

test("roundHasUnsubmittedChanges returns false when drafts, notes, and diagrams match the submission", () => {
  const baseline = sceneWithText("Original");
  assert.equal(
    roundHasUnsubmittedChanges({
      submission: {
        answers: [{ question_id: "Q1", selected_option: "A", note: "Keep it simple" }],
        notes: "Overall note",
        images: [],
        source: "board",
        created_at: "2026-12-31T10:00:00Z",
      },
      drafts: [
        { question_id: "Q1", selected_option: "A", note: "  Keep it simple  ", state: "queued" },
        { question_id: "Notes", selected_option: null, note: "Overall note", state: "queued" },
      ],
      scenes: [
        {
          question_id: "Q1",
          diagram_id: "flow",
          revision: "rev-1",
          baseline,
          scene: sceneWithText("Original"),
        },
      ],
    }),
    false,
  );
});

test("roundHasUnsubmittedChanges detects changed options, notes, cleared answers, and diagram edits", () => {
  const baseSubmission = {
    answers: [{ question_id: "Q1", selected_option: "A", note: "Initial" }],
    notes: null,
    images: [],
    source: "board" as const,
    created_at: "2026-12-31T10:00:00Z",
  };

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: baseSubmission,
      drafts: [{ question_id: "Q1", selected_option: "B", note: "Initial", state: "queued" }],
      scenes: [],
    }),
    true,
  );

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: baseSubmission,
      drafts: [
        { question_id: "Q1", selected_option: "A", note: "Initial", state: "queued" },
        { question_id: "Notes", selected_option: null, note: "New note", state: "queued" },
      ],
      scenes: [],
    }),
    true,
  );

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: baseSubmission,
      drafts: [],
      scenes: [],
    }),
    true,
  );

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: baseSubmission,
      drafts: [{ question_id: "Q1", selected_option: "A", note: "Initial", state: "queued" }],
      scenes: [
        {
          question_id: "Q1",
          diagram_id: "flow",
          revision: "rev-2",
          baseline: sceneWithText("Original"),
          scene: sceneWithText("Edited"),
        },
      ],
    }),
    true,
  );
});

test("roundHasUnsubmittedChanges handles pinned diagram revisions and legacy deliveries", () => {
  const baseline = sceneWithText("Original");
  const edited = sceneWithText("Edited");

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: {
        answers: [{ question_id: "Q1", selected_option: null, note: null }],
        notes: null,
        images: [{ question_id: "Q1", diagram_id: "flow", scene_revision: "rev-2" }],
        source: "board",
        created_at: "2026-12-31T10:00:00Z",
      },
      drafts: [],
      scenes: [{ question_id: "Q1", diagram_id: "flow", revision: "rev-2", baseline, scene: edited }],
    }),
    false,
  );

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: {
        answers: [],
        notes: null,
        images: [],
        source: "legacy-delivery",
        created_at: "2026-12-31T10:00:00Z",
      },
      drafts: [
        {
          question_id: "Q1",
          selected_option: "A",
          note: null,
          state: "queued",
          updated_at: "2026-12-31T09:59:00Z",
        },
      ],
      scenes: [],
    }),
    false,
  );

  assert.equal(
    roundHasUnsubmittedChanges({
      submission: {
        answers: [],
        notes: null,
        images: [],
        source: "legacy-delivery",
        created_at: "2026-12-31T10:00:00Z",
      },
      drafts: [
        {
          question_id: "Q1",
          selected_option: "B",
          note: null,
          state: "queued",
          updated_at: "2026-12-31T10:05:00Z",
        },
      ],
      scenes: [],
    }),
    true,
  );
});
