---
name: draft-issues
description: Developer-invoked only. Draft one GitHub issue or a connected plan as editable Markdown files.
argument-hint: "[request, plan, spec, or issue reference]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

# Draft Issues

Turn a request, plan, specification, or conversation into either one focused issue draft or a connected set of vertical-slice issue drafts as editable local Markdown files. Never call `gh issue create` directly; always create and publish batches through the bundled script.

## 1. Gather context

Work from the conversation context and any argument supplied by the developer (a description, spec path, issue number, or issue URL). Fetch and read any referenced issue and its relevant links. Inspect the codebase as needed to ground boundaries and pre-factoring opportunities.

Done when: the scope, existing system boundaries, and any parent or prerequisite issues are established.

## 2. Scope assignments and decide labels

Size every implementation issue for **one agent, working alone, in one pass**, ending in a concrete testable result:

- Prefer fewer, substantial one-agent assignments over many small tickets.
- Give each assignment one coherent vertical slice with clear acceptance criteria and explicit dependencies (`Parent` and `Blocked by`).
- Describe any necessary browser verification directly in the acceptance criteria.

Decide labels for each draft (write exact GitHub label names on the `>` line—they are published verbatim without hidden translation):

- **Difficulty** (default on implementation assignments; omit if the developer explicitly opts out):
  - `[AI]-routine-difficulty`: low reasoning work (renames, cleanups, missing type hints).
  - `[AI]-basic-difficulty`: small refactoring, missing tests, or documentation updates.
  - `[AI]-advanced-difficulty`: multi-step work with expected outcomes, low bug risk, or straightforward UI work.
  - `[AI]-expert-difficulty`: multi-step complex work requiring careful judgment, complex UI design, wide context, or high bug risk.
- **Mode** (default on implementation assignments; omit if the developer explicitly opts out):
  - Default to **`[AI]-afk`**.
  - Choose **`[AI]-hitl`** only for a concrete expected need for human participation: subjective evaluation, interactive login, inaccessible credentials or configuration, or an undecided product requirement.
  - Account for authorized tools already available (for example, configuring a specified product through an authorized Stripe CLI is `[AI]-afk`; needing a Supabase URI that no available CLI or MCP can retrieve is `[AI]-hitl`).
  - UI work, complexity, and generic approval concerns do not imply `[AI]-hitl`. Mode predicts participation; it never waives authority checks or excuses stopping early.
- **Specification drafts**: always include `[AI]-spec` (plus any custom labels requested).
- **Custom labels**: include any extra labels the developer explicitly requests. Missing labels are created on publication without overwriting existing label styles.
- **Explicit opt-outs**: if the developer opts out of both difficulty and mode and requests no extra labels, either omit the `>` label line or write `> none` for a valid unlabelled implementation draft.

Done when: every assignment has a coherent one-agent scope, explicit dependencies, and labels matching the policy above.

## 3. Review the breakdown (multi-issue plans)

For a connected multi-issue plan, present the proposed breakdown first—showing title, summary, parent, blocked-by relationships, and labels—and wait for developer approval before creating draft files, **unless** the developer already approved the breakdown or explicitly directed you to draft immediately. For a single clear assignment, proceed directly to drafting (if the scope is too large for one agent, tell the developer and ask whether to narrow or split it).

Breakdown or draft approval alone is **never** publication consent.

Done when: the breakdown is approved (or single-assignment / pre-approved drafting applies).

## 4. Create the portable batch and write Markdown drafts

Run the bundled script beside this `SKILL.md` from the target checkout (use `python` on Windows when `python3` is unavailable):

- For a new independent set:
  ```bash
  python3 "<skill-directory>/scripts/issue_drafts.py" start --name "<short-readable-name>"
  ```
- To continue an existing batch, run `list` first and confirm the target batch when more than one exists:
  ```bash
  python3 "<skill-directory>/scripts/issue_drafts.py" list
  ```

Write one human-editable Markdown file per issue inside the batch directory using readable, ordered filenames (for example `01-spec.md`, `02-board.md`, `03-api.md`):

<issue-template>
# {Issue title}

> {labels}

## Parent

01-spec.md

## What to build

Concise end-to-end behavior for this vertical slice.

## Acceptance criteria

- [ ] Concrete, testable outcome 1
- [ ] Concrete, testable outcome 2

## Blocked by

- 02-board.md
</issue-template>

- Omit `## Parent` when the issue has no parent. Write `None — can start immediately` under `## Blocked by` (or omit it) when unblocked.
- In `## Parent`, `## Blocked by`, and body prose, reference same-batch drafts by their plain readable filename (`01-spec.md`, `02-board.md`) with no backticks or path prefixes. Reference existing GitHub issues by `#<number>` or full GitHub issue URL. Publication rewrites same-batch filenames to real `#<number>` references and creates verified native GitHub sub-issue and blocking links.

Done when: all planned Markdown files are written in the batch directory with valid metadata and references.

## 5. Hand off (or publish only on explicit request)

- Default: report the batch ID, target repository, and relative file paths so the developer can review and edit the Markdown directly (including from a fresh conversation or another provider). Mention `publish-issues` for offline preview (`--dry`) or publication.
- Only when the developer explicitly asked to publish in this request (not merely approving a breakdown or drafts): run offline validation or live publication via the bundled script:
  ```bash
  python3 "<skill-directory>/scripts/issue_drafts.py" publish --batch "<batch-id>" --dry
  python3 "<skill-directory>/scripts/issue_drafts.py" publish --batch "<batch-id>"
  ```
  Report the returned issue URLs, verified links, and any failures or recovery steps.

Done when: the developer has the editable draft paths for review, or explicit publication has completed and been reported faithfully.
