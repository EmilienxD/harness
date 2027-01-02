# Usage Limit Wait

Platforms: **Claude Code, ChatGPT**.

Pause a Claude Code or ChatGPT session when the provider reports an exhausted subscription usage window, then let work continue after the window resets.

## When to use it

Use Usage Limit Wait for long-running sessions where you would rather wait through a subscription reset than fail a turn at the limit. It does not extend or bypass subscription limits.

## Install

```bash
harness install usage-limit-wait
```

Choose Claude Code or ChatGPT with `--platform`, and see [Get started](../../getting-started.md) for scope options. Restart your agent after installation.

## Configuration

Usage Limit Wait has no TOML policy file or editable wait schedule. It operates at the project or user scope where you install it and follows the provider's reported reset window.

## Limits

- Depends on the provider's usage reader supplying a usable reset signal.
- If reading usage state fails, the hook fails open instead of stalling the session.
- **Pi:** Not supported. Token and cost telemetry does not provide a subscription quota reset signal.
- **Grok Build:** Not supported. Usage-limit waiting is not supported for Grok Build.
