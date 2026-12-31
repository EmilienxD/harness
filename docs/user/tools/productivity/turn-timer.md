# Turn timer

Platforms: **Pi**.

Display elapsed time beside Pi's `Working` label while a request runs, and show the total duration once the turn finishes.

## Install

```bash
harness install turn-timer --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `turn-timer` when you want a lightweight stopwatch to see how long a turn (including tool calls and automatic continuations) is taking.

## How it works

No commands or configuration are needed:

- The timer starts when you submit a prompt and displays `Working · 0m 12s` beside Pi's working indicator.
- Tool calls and automatic continuations keep the same timer running.
- When the turn settles, a muted `Worked · 1m 05s` summary stays above the editor until your next prompt starts a new timer.

## Notes and caveats

- Reloading or changing sessions clears the displayed duration.
- Does not alter saved conversation history or model settings.

