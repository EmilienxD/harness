---
name: cleanup-git
description: Developer-invoked only. Agents must not invoke this skill on their own. Inspect local branches and worktrees, explain each one, and apply only specifically approved cleanup.
argument-hint: "[instructions]"
disable-model-invocation: true
---

# Cleanup Git

Inspect every local branch and worktree in the target repository, explain what should be kept or cleaned up, and apply only cleanup actions the developer specifically approves. Treat any text alongside the invocation as optional natural-language guidance (such as focus, target branch, or explicit named approvals); bare invocation inspects the current repository.

## Process

### 1. Scan

1. Run the bundled read-only inventory script from the target checkout as the first inventory step, resolving `<skill-directory>` relative to this `SKILL.md`:

   ```text
   python <skill-directory>/scripts/inventory.py
   ```

   This read-only script runs without arguments from the target checkout and emits a compact TOON `# Git cleanup inventory` covering repository/target resolution, branch tips and upstreams, divergence and target ancestry, deletion protections, worktree registrations/locks/files/submodules/operations, snapshot consistency, and GitHub PR/issue state when `gh` is available. It bounds per-worktree `changes` and `ignored` previews while preserving `changes_count`, `changes_omitted`, `ignored_count`, `ignored_omitted`, `clean`, and `removal_blockers`; omitted entries are never evidence of a clean checkout. Optional flags: `--all-files` (unbounded file lists), `--no-github` (fast local-only rescan without `gh` calls), and `--include-codex-trust` (opt-in check for missing Codex trust entries in the repository's neighborhood). Note: running inside a workspace-scoped command sandbox can block sibling worktree directories (causing Git to report them as `prunable`) and `gh` configuration access; if `access_restricted: true` or the `access-restricted` blocker appears on existing paths, rerun outside the sandbox (with developer approval) or inspect directly rather than treating the worktree as missing or corrupt. Run direct read-only `git`/`gh` commands whenever deeper inspection is needed or if the script cannot run.
2. Check project rules (such as `AGENTS.md`, `CLAUDE.md`, and Git config) for Git/GitHub cleanup, protected branches, and worktree lifecycle. Project and developer rules that conflict with the defaults below take precedence.
3. Identify **project-protected branches** that must stay untouched. The script treats these defaults as protected (non-exhaustive): `main`, `master`, `develop`, `development`, `dev`, `staging`, `stage`, `production`, `prod`, `release`, `releases`, `release/*`, `stable`, `current`, `trunk`, `integration`, `int`, `preprod`, `pre-production`, `preproduction`, the resolved target branch, and any branch with `branch.<name>.deleteMerged=false`.
4. Apply every matching rule below:

| State | Action |
| --- | --- |
| Current branch tip is an ancestor of the selected target; no protection or worktree applies | Propose branch deletion. |
| Commits remain outside the target | Preserve and explain the remaining work. |
| Squash/rebase merge or cherry-picked changes | Inspect content and PR evidence with direct read-only `git`/`gh`; preserve unless the developer approves the specific rewritten-history case. |
| Merged PR followed by local commits | Preserve the later work. |
| Open PR, including a draft | Preserve. |
| Closed PR or deleted remote branch | Require independent merge evidence. |
| No upstream or PR, or `gh` unavailable | Never assume missing `gh` means merged; use target ancestry or independent read-only evidence, and preserve if uncertain. |
| Default, target, `main`/`master`, `develop`/`development`, `release/*`, project-protected branch, or `branch.<name>.deleteMerged=false` | Preserve. |
| Another local branch tracks this branch | Preserve and report the dependency. |
| Branch checked out in a worktree | Preserve by default. Propose linked-worktree removal separately only when merged, inactive, and fully inspected. |
| Current, main, bare, detached, or locked worktree | Preserve. |
| Staged, unstaged, untracked, conflicted, ignored, or omitted files (`changes_omitted > 0` / `ignored_omitted > 0`) | Preserve; inspect and explain local files before any separately requested discard. |
| Merge, rebase, am, cherry-pick, revert, sequencer, or bisect state | Preserve the affected worktree and branch. |
| Worktree has submodules | Preserve; inspect submodule repositories separately if removal is requested. |
| Missing, inaccessible, moved, or prunable worktree | Investigate registration and storage availability before proposing repair or specific stale-metadata cleanup. |
| Shallow history, failed checks, inconsistent snapshot, missing/invalid target, or unknown required PR state | Resolve the missing facts with direct read-only `git`/`gh` or preserve. |
| Remote integration is required but remote refs were not refreshed | Fetch the selected target and refresh the inventory; preserve if verification is unavailable. |
| Repository, tips, mappings, or file state changes | Reassess the affected action. |

Done when: every local branch and worktree is accounted for with live read-only evidence, and every unresolved, protected, or uncertain item is marked to preserve.

### 2. Report

Present every local branch and worktree with its proposed action and concrete rationale. Explain remaining work, blockers, omitted-file counts, and unresolved facts. Propose linked-worktree removals separately from branch deletions, naming each exact worktree path and branch. Preserve uncertain work by default.

### 3. Apply

Obtain specific developer approval for each named cleanup action unless the developer already approved that exact named action. Immediately before each approved mutation, recheck live state on the affected branch or worktree, preferring targeted read-only `git` commands (`git rev-parse`, `git worktree list --porcelain`, `git status --porcelain`), or `<skill-directory>/scripts/inventory.py --no-github` when rechecking multiple targets at once; if anything changed since the report, stop and reassess before acting. Execute only the approved removals and deletions directly with Git commands (the inventory script is strictly read-only), following the developer's decisions, user rules, and project rules.
