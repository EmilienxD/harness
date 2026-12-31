# Lavish

Platforms: **Claude Code, ChatGPT, Pi**.

Install with `harness install lavish`. See [Get started](../../getting-started.md) for provider and scope options.

## When to use

Use `lavish` to create interactive HTML artifacts that you can inspect and review in a browser—helpful when a visual artifact communicates an idea better than a chat response.

## Invocation

| Agent | Invocation |
| --- | --- |
| Claude Code | `/lavish [request]` |
| ChatGPT | `$lavish [request]` |
| Pi | `/skill:lavish [request]` |

Antigravity is not currently supported for `lavish`.

## Prerequisites and limits

Requires `git`, Node.js with `npm`, and network access during installation and use. This package installs the upstream Lavish skill. See the [Lavish usage guide](https://github.com/kunchenguid/lavish-axi#quick-start) for its browser workflow.
