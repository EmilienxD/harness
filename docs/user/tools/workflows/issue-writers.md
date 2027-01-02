# Issue writers

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Turn a conversation, request, or plan into editable local Markdown specifications and GitHub issue drafts, preview them offline, and publish with verified native GitHub links when ready. Install with `harness install issue-writers`. See [Get started](../../getting-started.md) for provider options.

## When to use

Both skills are developer-invoked only and install standalone with no provider hooks, settings fragments, or Pi extensions:

- **`to-spec`**: synthesizes the conversation and codebase into a specification in chat by default (no files created), or writes an editable specification draft when explicitly requested.
- **`draft-issues`**: drafts a focused single-agent assignment or a connected multi-issue plan as editable Markdown files. For multi-issue plans, it reviews the proposed breakdown before drafting unless you already approved or asked to draft immediately. It can also list, resume, preview, or publish existing draft batches without creating new files.

## Invocation

| Agent | Write a spec | Draft or manage issues |
| --- | --- | --- |
| Claude Code | `/to-spec [focus or draft request]` | `/draft-issues [request, plan, or batch]` |
| ChatGPT | `$to-spec [focus or draft request]` | `$draft-issues [request, plan, or batch]` |
| Pi | `/skill:to-spec [focus or draft request]` | `/skill:draft-issues [request, plan, or batch]` |
| Antigravity | `/to-spec [focus or draft request]` | `/draft-issues [request, plan, or batch]` |
| Grok Build | `/to-spec [focus or draft request]` | `/draft-issues [request, plan, or batch]` |

After creating editable drafts, either skill can preview, publish, or keep editing. Ask for "draft only" to stop before publication.

## Portable Markdown batches

Each independent set of drafts lives in its own Git-ignored directory under `.harness/issue-drafts/<readable-name>-<id>/`. Before writing any Markdown, the skill verifies that Git ignores every planned file without editing your tracked `.gitignore`. If Git exclusion cannot be verified (for example, inside a restricted sandbox), drafts stay in chat instead of risking untracked files in your repository.

- Drafts are ordinary Markdown files with readable names such as `01-spec.md` and `02-board.md`.
- Same-batch references in `## Parent`, `## Blocked by`, and body prose use plain filenames (`01-spec.md`, `02-board.md`). Existing GitHub issues use `#42` or full issue URLs.
- Multiple batches can coexist and be resumed from a fresh session or a different provider. Drafts do not expire.

## Labels and mode defaults

Drafts use exact GitHub label names directly on the `>` line. Implementation assignments default to `[AI]-<routine|basic|advanced|expert>-difficulty` and `[AI]-afk`, preserving existing repository labels and creating missing ones automatically:

- **AFK by default**: `[AI]-hitl` is reserved for concrete expected human participation (subjective evaluation, interactive login, inaccessible credentials, or an undecided product requirement), accounting for tools already available. UI work, complexity, and generic approval concerns alone do not imply HITL.
- **Specifications**: specification drafts always carry `[AI]-spec` plus any custom labels you request.
- **Opt-outs and custom labels**: omit the `>` line or write `> none` for an unlabeled implementation draft, or request custom labels. Malformed label metadata is rejected before publication.

## Preview, publish, and recovery

- **Offline preview**: before publishing, a dry run makes zero GitHub calls and validates the entire batch: target repository, labels, parent/blocker graph, publication order, body-limit splits, and any errors (such as cycles, missing dependencies, or malformed metadata).
- **Explicit consent**: saying "Yes" to "Publish these drafts to GitHub?" authorizes publication. Approving draft contents alone does not. If drafts change after a preview, a new preview and approval are required.
- **Native GitHub links**: live publication rewrites references to real `#<number>` values, splits oversized bodies into continuation comments, and creates and verifies native GitHub sub-issue and blocking dependency links via the API.
- **Safe recovery**: progress is tracked per batch and guarded against concurrent edits. If a network timeout interrupts publication, resuming on the same batch reconciles safely without creating duplicate issues or losing unpublished drafts.

## Prerequisites

Install `git`, Python 3.11+, and the GitHub CLI (`gh`), then sign in to GitHub with access to the target repository. Creating, listing, and previewing drafts work offline without network access.

## Upgrading from older releases

- **From `3.1.0`:** the separate standalone publisher skill is retired; publishing is now built into both `to-spec` and `draft-issues`. Existing draft batches and publication progress remain intact, and locally modified files are preserved.
- **From `2.3.14`:** older flat `.harness/issue-drafts/` drafts and interrupted publication states are preserved and migrated safely when you list or resume them.
