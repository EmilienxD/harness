# Redirect Subagents

Platforms: **Claude Code**.

Intercept configured Claude Code built-in `Agent` subagents and run them through another command or provider, returning the result to the parent session.

## When to use it

Use Redirect Subagents when you want specific built-in Claude Agent tasks (such as `Explore`) handled by another local backend or model profile (for example, to reduce Claude subscription usage).

It only affects Claude Code's built-in `Agent` tool. It does not change top-level Claude sessions or Harness's separate `subagents` delegation package.

## Install

```bash
harness install redirect-subagents --platform claude
```

See [Get started](../../getting-started.md) for scope options. Restart Claude Code after installation.

## Configure routes

Edit the starter file created at `.claude/harness-redirect-subagents/subagents.json`. Its `Explore` example ships with `"disabled": true`, so no route is active until you enable one:

```json
{
  "Explore": "auto"
}
```

The shorthand `"auto"` runs `claude -p --model auto`. You can also use an object to specify a custom `command`, or `profile`, `model`, and `effort` for the `clauder` backend. Set `"disabled": true` to turn a route off without deleting it.

User-scope routes live at `~/.claude/harness-redirect-subagents/subagents.json` under `agents` and require a `projects` list of allowed project roots. Project routes override user routes.

Harness preserves your edited configuration on upgrade. Local job state stored alongside the config is git-ignored.

## Limits

- Routes are local configuration; the target executable must be installed and working on your machine, or the redirected call fails.
- This guard is Claude Code-only. On Pi, use the persistent `subagents` delegation workflow instead.
