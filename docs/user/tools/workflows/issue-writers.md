# Issue writers

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Turn a conversation, request, or plan into editable local Markdown specifications and GitHub issue drafts, then preview offline and publish with verified native GitHub links when ready. Install with `harness install issue-writers`. See [Get started](../../getting-started.md) for provider options.

## Choose a skill

Both skills are developer-invoked and install as standalone skills across Claude Code (`/name`), ChatGPT (`$name`), Pi (`/skill:name`), and Antigravity (`/name`), with no provider hooks, settings fragments, or Pi extensions:

- `to-spec`: synthesizes the conversation and codebase into a specification directly in chat by default (no draft files created), or writes an editable specification draft when explicitly requested.
- `draft-issues`: drafts either one focused one-agent assignment or a connected multi-issue plan as editable Markdown files. For multi-issue plans, it reviews the proposed breakdown before drafting unless you already approved or explicitly directed immediate drafting.

After an editable draft, either skill can preview, publish or keep editing. Ask for draft only to stop there. A fresh session can use `draft-issues` to list batches or resume one without creating new files. When multiple batches match, specify which one.

## Portable Markdown batches

Each independent set of drafts lives in its own Git-ignored directory under `.harness/issue-drafts/<readable-name>-<id>/`. Starting a batch adds `.harness/issue-drafts/` to the local `.git/info/exclude` when writable; it never edits tracked `.gitignore`. In a fresh Windows checkout the Codex workspace-write sandbox can prevent that local Git edit. Before either skill writes Markdown it verifies that Git ignores each planned file. If needed it creates an untracked `.harness/issue-drafts/.gitignore` for that directory alone and checks again. It never replaces existing ignore rules or writes private drafts over tracked files. If Git exclusion cannot be verified, the drafts remain in chat.

- Drafts are ordinary human-editable Markdown files with readable names such as `01-spec.md` and `02-board.md`.
- Same-batch references in `## Parent`, `## Blocked by`, and body prose use plain filenames (`01-spec.md`, `02-board.md`). Existing GitHub issues use `#42` or full issue URLs.
- Multiple independent batches can coexist and be resumed from a fresh conversation or a different provider. Drafts do not expire after seven days.
- Upgrading from `3.1.0` retires the standalone publisher. The installer leaves locally modified files alone and keeps shared files until the other provider is upgraded. Existing draft batches and publication progress stay in place.
- If you upgraded from `2.3.14` with existing flat `.harness/issue-drafts/<session>.issue-*.md` drafts or an interrupted `.publishing` file, `list`, `migrate`, and `publish` preserve your edits and migrate/reconcile them safely.

## Labels and mode defaults

Drafts use the exact GitHub label names directly on the `>` line (no hidden alias rewriting). Assignments default to `[AI]-<routine|basic|advanced|expert>-difficulty` and `[AI]-afk`, keeping existing repository label styles untouched and creating missing labels automatically:

- **AFK by default**: `[AI]-hitl` is reserved for concrete expected human participation (subjective evaluation, interactive login, inaccessible credentials/configuration, or an undecided product requirement), accounting for authorized CLI/MCP tools already available. UI work, complexity, and generic approval concerns do not imply HITL.
- **Specifications**: specification drafts always carry `[AI]-spec` plus any custom labels requested.
- **Opt-outs and custom labels**: you can opt out of difficulty and/or mode (omit the `>` line or write `> none` for a valid unlabelled implementation draft) or request custom labels. Malformed label metadata is rejected before publication.
- **Browser checks**: there is no automatic `chrome` label or alias; describe required browser verification directly in acceptance criteria.

## Preview, publish, and recovery

Every installed skill bundles `scripts/issue_drafts.py` (`start`, `list`, `migrate`, `publish --dry`, `publish`) backed by `issues_core.py`:

- **Offline dry run**: a preview (`publish --dry`) makes zero GitHub calls and validates the entire batch—showing target repository, batch digest, labels, parent/blocker graph, publication order, body-limit splits, and any errors (escaping references, cycles, wrong repository, missing/ambiguous dependencies, or malformed metadata).
- **Consent**: “Yes” to “Publish these drafts to GitHub?” authorizes publication. “Yes” to “Publish or preview?” does not. A dry run stops after preview; later publication uses the reviewed digest. Changed drafts need a new preview and approval.
- **Native GitHub graph**: live publication rewrites references to real `#<number>` values, splits oversized bodies into continuation comments, and creates and verifies **native GitHub sub-issue and blocking dependency links** via the GitHub API—not just body text.
- **Safe recovery**: progress (created issue IDs, continuation comments, parent links, and blocker links) is tracked in the batch directory and protected by a per-batch OS lock plus concurrent-edit checks. If a run times out after remote creation, commenting, or linking, resuming publication on the same batch reconciles by title, body digest, and labels (never guessing from title alone) and resumes without creating duplicates or losing unpublished drafts.

## Requirements

Install Git, Python 3.11+, and the GitHub CLI (`gh`), then sign in to GitHub with access to the target repository. Offline batch creation, listing, and dry-run previews do not require network access.
