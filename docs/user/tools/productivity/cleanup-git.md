# Cleanup git

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Audit every local branch and worktree in your repository, see a clear explanation of what is safe to keep or remove, and apply only the cleanup actions you explicitly approve.

`cleanup-git` is a standalone skill with no provider hooks, background extensions, or global commands. It is **developer-invoked only**: agents will not run it automatically.

## Install

```bash
harness install cleanup-git
```

See [installation and scope](../../getting-started.md) for `--platform` and `--scope` options.

## Usage

| Agent | Bare invocation | With guidance |
| --- | --- | --- |
| Claude Code | `/cleanup-git` | `/cleanup-git focus on linked worktrees` |
| ChatGPT/Codex | `$cleanup-git` | `$cleanup-git check branches against origin/main` |
| Pi | `/skill:cleanup-git` | `/skill:cleanup-git inspect merged feature branches` |
| Antigravity | `/cleanup-git` | `/cleanup-git focus on linked worktrees` |
| Grok Build | `/cleanup-git` | `/cleanup-git focus on linked worktrees` |

## What it checks and how it works

1. **Read-only inventory:** Runs a bundled read-only inventory script from your checkout to gather local branches, upstreams, divergence and merge ancestry, protected branches (including `branch.<name>.deleteMerged=false`), worktree registrations and locks, tracked/untracked/ignored files, submodules, in-progress Git operations, and snapshot consistency. When `gh` is available, it also checks GitHub PR and issue state. Missing `gh` is never treated as proof that a branch is merged.
   - File previews are bounded with explicit omitted counts, so omitted files are never mistaken for a clean checkout.
   - Optional flags support full file lists (`--all-files`), fast local-only rescans (`--no-github`), and opt-in Codex trust checks (`--include-codex-trust`).
2. **Deeper read-only inspection:** When needed (for example, rewritten history, squash/rebase merges, or sandbox-restricted sibling worktree paths), the agent runs targeted read-only `git`/`gh` commands before drawing conclusions.
3. **Clear report:** Every local branch and worktree is reported with a proposed action and rationale. Uncertain, protected, dirty, locked, or active work is preserved by default. Linked-worktree removals are proposed separately from branch deletions by exact path and branch name.
4. **Approval and recheck:** Nothing is deleted without your explicit approval for each named action. Immediately before executing an approved Git command, the agent rechecks live state and stops to reassess if anything changed.

## Prerequisites

- **`git`** on `PATH` (required).
- **Python 3.11+** recommended to run the bundled inventory script (the agent falls back to direct read-only `git`/`gh` commands if unavailable).
- **`gh`** (optional) for GitHub PR and issue status.
