# Prefer Fewer Comments

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Encourage concise comments and docstrings in newly written code.

## When to use it

Use it when agent-generated explanations are cluttering otherwise readable code.

## Install

```bash
harness install prefer-fewer-comments
```

Add `--platform pi` for Pi, `--platform antigravity` for Antigravity, or choose another provider with the options in [Get started](../../getting-started.md). Restart your agent (or start a new Antigravity session; in Pi run `/reload` and approve project resources when prompted).

## Use it

Review the installed comment-budget policy and adjust limits for your project. The tool reports commentary that exceeds the configured budget. Treat the feedback as guidance. It does not block the edit. Keep comments that explain non-obvious constraints or important reasoning. Shell writes and unsupported custom tools may not receive the same feedback.

## Limits

This is a guardrail for supported agent tool calls, not a security sandbox. Start the session in the project whose policies you want to use.

On Antigravity (`agy`), the hook tracks native `write_file` and `edit_file` calls via `PreToolUse` before-snapshots correlated by `(conversationId, toolCall.id)` and `PostToolUse` diff checks, appending non-blocking advice via `overwriteResult` while preserving the original tool output. Shell writes through `run_command`, MCP tools, and other unsupported tools are outside native Antigravity coverage.

See [Configuration](../../configuration.md#guard-policies) for scope and customization.
