# Cleanup git

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Install with `harness install cleanup-git`. See [installation and scope](../../getting-started.md).

## Invocation

`cleanup-git` is developer-invoked only; agents do not trigger it automatically.

| Agent | Bare invocation | With natural instructions |
| --- | --- | --- |
| Claude Code | `/cleanup-git` | `/cleanup-git focus on linked worktrees` |
| ChatGPT | `$cleanup-git` | `$cleanup-git check branches against origin/main` |
| Pi | `/skill:cleanup-git` | `/skill:cleanup-git inspect merged feature branches` |
| Antigravity | `/cleanup-git` | `/cleanup-git focus on linked worktrees` |

There are no provider hooks, settings fragments, Pi extensions, or Pi-only `/cleanup-git` aliases.

## What happens

1. As the first inventory step, the agent runs the bundled read-only `scripts/inventory.py` script (resolved relative to the installed `SKILL.md`) from the target checkout.
2. The script emits a compact TOON **Git cleanup inventory** covering target resolution, local branches, upstreams, divergence and merge ancestry, protected branches and `branch.<name>.deleteMerged=false` policies, worktree registrations and locks, tracked/untracked/ignored files (with bounded previews and explicit omitted counts so omitted files are never mistaken for a clean checkout), submodules, ongoing Git operations, snapshot consistency, and optional GitHub PR/issue state when `gh` is available. Missing `gh` is never treated as proof of merge.
3. The agent inspects additional read-only `git`/`gh` facts when needed (for example, rewritten history, omitted files via `--all-files` or `git status`, fast local rescans via `--no-github`, opt-in Codex trust checks via `--include-codex-trust`, or unsandboxed inspection when `access-restricted` is flagged on existing sibling worktrees), then reports every branch and worktree with its rationale.
4. Linked-worktree removals and branch deletions are proposed separately by exact name. Uncertain work is preserved by default. Before executing any specifically approved Git mutation, the agent rechecks live state (preferring targeted read-only `git` commands) and reassesses if anything changed.

## Files and prerequisites

Requires `git` on `PATH`; `scripts/inventory.py` uses Python 3.11+ (falling back to direct read-only `git`/`gh` commands if unavailable), and `gh` is optional. The package installs a standalone skill directory (`SKILL.md` and `scripts/inventory.py`, plus `agents/openai.yaml` on ChatGPT) with no hooks, configuration fragments, global commands, daemons, or `pi-transport` dependency.

## Pi usage

Invoke natively with `/skill:cleanup-git` (project and user scopes). Scripted E2E journeys verify native skill discovery, explicit execution of the bundled read-only inventory script, refusal to mutate without approval, live rechecking when branch state changes before cleanup, and clean receipt-driven removal; unscripted cleanup judgment remains outside automated checks.
