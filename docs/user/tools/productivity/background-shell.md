# Background shell

Platforms: **Pi**.

Run long or persistent shell commands in the background while the agent continues other work, with automatic completion notifications and a live job inspector.

## Install

```bash
harness install background-shell --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `background-shell` for persistent processes such as dev servers, file watchers, and log monitors, or for long-running commands you do not want blocking the turn. Ordinary finite commands (tests, builds, installs, linting) still run in the foreground by default.

## How to use it

- **Start a job:** Ask the agent to run a command in the background. On Windows, both Bash and PowerShell are supported; on macOS and Linux, Bash is supported.
- **Automatic handoff:** Foreground commands that run longer than 120 seconds automatically move to the background without restarting, returning a job ID and log path.
- **Inspect or stop jobs:** Run **`/ps`** to open the live job panel, follow recent output, or cancel a running job. You can also ask the agent to check a job's status or cancel it by ID.
- **Completion notifications:** When a background job finishes, the agent receives an automatic notification with its exit status and recent output. Background launch confirms the job started, not that its work is complete.

## Limits and caveats

- Up to **8** background jobs can run at once (up to **64** retained per session).
- Logs keep the first **16 MiB** of output; recent output notifications include the last **8 KiB**.
- Passing an explicit `timeout` sets a hard limit that terminates the command (and its process tree) whether it runs in the foreground or background. Omit it for processes that should keep running.
- Jobs belong to the live session. Keep Pi open: reloading, changing sessions, navigating the session tree, or exiting Pi cancels running jobs and clears their logs.

