# Environment context

Platforms: **Pi**.

Automatically give Pi your operating system, timezone, session-start timestamp, and a compact Git status snapshot before each run.

## Install

```bash
harness install environment-context --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `environment-context` so the agent starts every run aware of your OS and working-tree state without having to spend a tool call running `git status` first.

## How it works

No commands or configuration are needed. After installation and reload:

- **Environment snapshot (once per session):** Includes OS name/version, CPU architecture, local timezone, and session-start timestamp. The timestamp is fixed at session start; it is not a live clock.
- **Git status snapshot (refreshed before every run):** Reports the current branch and full counts for changed, modified, added, deleted, renamed, copied, untracked, conflicted, staged, and unstaged files. Up to 12 changed entries are listed; if there are more, the list is shortened while the counts still cover the entire working tree.
- Outside a Git repository, or if Git is missing or times out (2-second limit), Pi notes that Git status is unavailable.

## Notes and caveats

- Git inspection is strictly read-only.
- Because the status snapshot is taken at run start, it may go stale while the agent edits files. The agent should recheck `git status` before destructive actions.

