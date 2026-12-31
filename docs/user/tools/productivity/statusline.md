# Statusline

Platforms: **Pi**.

Show project, Git branch, provider, model, thinking level, and context usage in a compact Pi footer.

## Install

```bash
harness install statusline --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `statusline` to keep your active branch, model, reasoning effort, and context budget visible at a glance without cluttering the terminal.

## Reading the footer

The footer displays:

- **Project name** and **Git branch** (`main` is highlighted in red)
- **Provider**, **model ID**, and **thinking level**
- **Context usage** as `used/threshold/window` — for example, `125k/200k/256k` means 125,000 tokens used in a 256,000-token window, with automatic compaction at 200,000.
  - `off` as the threshold means automatic compaction is disabled.
  - `?` indicates a value is unavailable.
  - Usage color reflects pressure against the budget: **green** (< 50%), **blue** (50–74%), **yellow** (75–89%), and **red** (90%+).

## Notes and caveats

- On narrow terminals, the footer wraps to a second row and progressively hides lower-priority fields so it stays readable.
- Install only one custom-footer extension at a time.

