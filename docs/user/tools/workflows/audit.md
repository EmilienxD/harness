# Audit

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Install with `harness install audit`. See [installation and scope](../../getting-started.md).

## When to use

Use `audit` for a read-only assessment of a codebase or selected scope. It supports general, security, architecture, quality, performance, reliability, testing, dependencies, and privacy lenses, as well as any custom focus you describe in plain language.

## Invocation

Invoke the skill alone for a general audit of the current codebase, or add natural-language instructions for scope, focus, explorer preferences, or skipping file output—there is no flag grammar to memorize:

| Agent | Bare invocation | With natural instructions |
| --- | --- | --- |
| Claude Code | `/audit` | `/audit focus on security in src/auth, work solo, don't save` |
| ChatGPT | `$audit` | `$audit architecture review of apps/api using 2 explorers` |
| Pi | `/skill:audit` | `/skill:audit check reliability and error handling in src/worker` |
| Antigravity | `/audit` | `/audit focus on security in src/auth, work solo` |

`audit` is developer-invoked only; agents do not trigger it automatically.

## What happens

1. The agent captures the repository baseline (date, repo, branch or detached HEAD, commit SHA, and pre-audit dirty state) and surveys the requested scope cheaply.
2. Based on complexity, independent areas, context pressure, and available delegation tools (or your explicit preference), it works solo or dispatches a few substantial explorer assignments.
3. Explorers own distinct primary areas, may follow relevant dependencies across boundaries inside scope, and settle before the main agent synthesizes—the main agent waits rather than auditing concurrently and accounts for any failed or incomplete assignment.
4. Findings are verified against the code, deduplicated, prioritized by practical impact, and saved by default as a self-contained Markdown report under `.harness/audits/` with a collision-safe filename. Each finding has a stable report-local ID (`AUD-001`, …), a Markdown checkbox (convenience only—live code outranks the report), exact location links, evidence, impact, severity, confidence, repair difficulty, recommendation, and confirmation/validation steps.
5. The agent ensures `.harness/audits/` is ignored locally via `.git/info/exclude` (or the active worktree's `git rev-parse --git-path info/exclude`) and verifies `git check-ignore` before writing. Tracked `.gitignore`, source files, and pre-existing dirty edits stay untouched. If you ask not to save—or if safe Git-ignored saving cannot be confirmed—no files are written and the full report is returned in chat.

## Files and prerequisites

Claude Code, ChatGPT, Pi, and Antigravity are supported. The skill installs no project configuration or hooks and makes no source edits or automatic issue/follow-up actions. Saved reports live under `.harness/audits/` and are locally Git-ignored. Explorer delegation depends on the provider's available delegation tools; on Pi, install [subagents](../productivity/subagents.md) when you want Harness persistent explorers.

## Examples

- `/audit` — general audit of the current codebase, saved to `.harness/audits/YYYY-MM-DD-general.md`.
- `/audit security review of src/auth, solo, chat only` — scoped solo security audit returned in chat with no filesystem changes.
- `$audit check API and worker reliability using 3 explorers` — delegated reliability audit with cross-boundary verification and a saved Markdown report.

## Pi usage

Use `/skill:audit [instructions]`. The shared skill runs in the current session and delegates when delegation tools (such as [subagents](../productivity/subagents.md)) are available, disclosing limitations otherwise. Scripted discovery tests certify installation and native invocation, not unscripted audit judgment.
