# Clear alias

Platforms: **Pi**.

Adds `/clear` as an alias for Pi's `/new` command to start a fresh session quickly.

## Install

```bash
harness install clear-alias --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `clear-alias` if you are used to typing `/clear` (from Claude Code or your terminal) to begin a new conversation.

## How to use it

Run **`/clear`** to start a fresh session immediately without sending a model request. Existing saved sessions are not deleted.

