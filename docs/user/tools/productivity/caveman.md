# Caveman

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Switch the agent to an ultra-compressed communication style that cuts filler words while keeping technical details, code, and exact error messages intact.

## Install

```bash
harness install caveman
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `caveman` when you want shorter, faster-to-scan replies (and fewer output tokens) during debugging, code review, or rapid iteration.

## How to use it

`caveman` is developer-invoked only; the agent will not turn it on automatically.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/caveman [request]` |
| Antigravity | `/caveman [request]` |
| Grok Build | `/caveman [request]` |
| ChatGPT | `$caveman [request]` |
| Pi | `/skill:caveman [request]` |

Once active, the terse style persists across every reply in the conversation. Say **"stop caveman"** or **"normal mode"** to switch back.

## What to expect

- Filler, articles, pleasantries, and hedging are dropped. Fragments, short synonyms, abbreviations (`DB`, `auth`, `config`), and arrows (`X -> Y`) are used instead.
- Technical terms, code blocks, and quoted error messages are never altered.
- The agent automatically switches back to full, clear wording for security warnings, irreversible action confirmations, or multi-step instructions where fragments could be misread, then resumes terse mode afterward.
- If a reply is too compressed to follow, ask for clarification to get a fuller explanation.

