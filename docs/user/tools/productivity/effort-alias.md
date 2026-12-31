# Effort alias

Platforms: **Pi**.

Change Pi's reasoning effort level with a short `/effort` command (alias for `/thinking`).

## Install

```bash
harness install effort-alias --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `effort-alias` if you want to adjust reasoning depth quickly mid-session or are used to `/effort` from other CLIs.

## How to use it

- Run **`/effort <level>`** (for example, `/effort high`) to switch directly to a level supported by your active model.
- Run **`/effort`** with no argument to open a picker showing the levels your active model supports.

## Notes and caveats

- Unsupported values or cancelling the picker leave the current setting unchanged.
- Changes apply to the current session only. Use Pi's native thinking controls to change your startup default.

