# Tool inspector

Platforms: **Pi**.

See which tools are installed in Pi at startup and inspect any tool's description, parameters, and output contract with `/tools`.

## Install

```bash
harness install tool-inspector --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `tool-inspector` when debugging extensions, checking which tools are actually active in a session, or confirming the exact parameters a tool accepts.

## How to use it

- **Startup listing:** At session start, Pi prints a compact `[Tools]` section listing all installed tools. Press **`Ctrl+O`** to expand it with descriptions.
- **`/tools`:** Prints a full report of all installed tools, their descriptions, parameter schemas, and output contracts.
- **`/tools <name>`:** Inspects a single tool (for example, `/tools read`). Supports tab completion for tool names.

## Notes and caveats

- Inspection is strictly local: it does not execute tools or send a model request.
- If a Pi version does not support the startup listing hook, Pi shows a warning and `/tools` continues to work normally.

