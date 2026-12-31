---
name: draft-issues
description: Developer-invoked only. Draft a GitHub assignment or plan, or continue an existing issue batch.
argument-hint: "[request, plan, or existing batch]"
license: MIT
metadata:
  author: EMB
disable-model-invocation: true
---

# Draft Issues

**Existing work:** to list, preview, publish or resume an existing batch, go directly to [publishing](references/publishing.md) in this installed skill. Reuse it while in context; reload it when needed. No new drafts are required.

**New work:** ground each assignment in the conversation, referenced issues and relevant code. Prefer substantial vertical slices that one agent can complete alone in one pass. For a multi-issue plan, present titles, scope, labels, parents and blockers; wait for approval unless the developer already approved or asked to draft immediately. Draft a clear single assignment directly; ask about splitting an oversized one.

1. From the target checkout run `python3 "<installed-skill>/scripts/issue_drafts.py" start --name "<name>"` (use `python` on Windows if needed). To add to an existing batch use `list` instead; clarify multiple matches.
2. Before writing any Markdown, run `python3 "<installed-skill>/scripts/check_draft_storage.py" "<batch-id>" <filenames...>` with every intended filename. If it cannot verify Git exclusion, keep the drafts in chat and report why; do not write or publish them. On success write one Markdown file per assignment with an ordered readable filename, `# <title>`, a `>` label line, `## What to build` and `## Acceptance criteria` with testable checkboxes including any browser checks. Omit `## Parent` when there is no parent. Under `## Blocked by` list dependencies or write `None - can start immediately` (or omit the section). In these sections and body prose refer to drafts by plain filename (e.g. `01-spec.md`), and existing issues by number or URL.
3. Put exact GitHub labels on the label line. For implementation use `[AI]-routine-difficulty` (mechanical), `[AI]-basic-difficulty` (small refactor/tests/docs), `[AI]-advanced-difficulty` (multi-step, predictable), or `[AI]-expert-difficulty` (complex/high risk). Default to `[AI]-afk`; choose `[AI]-hitl` only for concrete human participation such as a subjective decision or inaccessible login, accounting for available authorized tools. UI work and routine approval alone do not imply HITL. Honor opt-outs for either label and include custom labels as requested; omit an empty label line or use `> none`. Specs always include `[AI]-spec`.
4. Report batch ID, target repository and editable paths. Offer publication, offline preview or further edits unless asked for draft only. If publication was explicitly requested, continue without asking twice. Use the publishing reference for this next step; approving draft contents alone does not authorize publication.
