# Calm

Platforms: **Pi**.

> **External tool:** Calm is a local fork of an external Pi extension originally created by Kun Chen ([`kunchenguid/dotfiles`](https://github.com/kunchenguid/dotfiles/tree/9a4a6387d0dd6f4bf9b8a5a732b406916bbbf95d/home/.pi/agent/extensions/calm), MIT License). It is adapted for Harness and included in the catalogue for convenience.

Reduce transcript noise by replacing bulky tool outputs and diffs with compact, temporary activity blocks.

## Install

```bash
harness install calm --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `calm` when long tool outputs, diffs, and search dumps clutter your terminal and make it hard to follow the agent's replies.

## How to use it

Calm is active after installation and reload. Run **`/calm`** at any time to toggle it off or back on. Your preference is saved across sessions.

- Each tool call appears in a compact temporary block showing the command, path, pattern, or query.
- A spinner marks running calls; green and red indicators mark success and failure.
- Completed tool blocks clear automatically after three seconds.
- Hidden thinking labels are also quieted while Calm is enabled.

## Notes and caveats

- Tool output and diffs are only hidden from the terminal transcript; the agent still sees the full results.
- Running `/export` or `/share` temporarily restores full rendering so exported transcripts include tool output.
- Toggle `/calm` off whenever you want to inspect full tool output or diffs live.

