# Zoom out

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Step up a layer of abstraction to get a concise map of an unfamiliar area of the codebase and how it connects to the rest of the system.

## Install

```bash
harness install zoom-out
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `zoom-out` before diving into individual functions when you are unfamiliar with a package, module, or feature and want to see its role and callers first.

## How to use it

`zoom-out` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/zoom-out [code area]` |
| Antigravity | `/zoom-out [code area]` |
| Grok Build | `/zoom-out [code area]` |
| ChatGPT | `$zoom-out [code area]` |
| Pi | `/skill:zoom-out [code area]` |

Example: `/zoom-out authentication middleware`.

## What to expect

The agent maps the relevant modules and their callers using the project's domain vocabulary so you can quickly decide which files or symbols to inspect next.

