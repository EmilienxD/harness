# Handoff

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Compact the current conversation into a temporary handoff document so a fresh agent or session can pick up where you left off.

## Install

```bash
harness install handoff
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `handoff` when switching sessions, handing work to another agent, or starting fresh after a long thread without losing context.

- Use **`handoff`** for a compact continuation summary.
- Use [`handoff-grilling`](./handoff-grilling.md) when transferring a `grill-me` design discussion whose full reasoning trail, rejected alternatives, and verbatim initial request must be preserved.

## How to use it

`handoff` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/handoff [next-session focus]` |
| Antigravity | `/handoff [next-session focus]` |
| Grok Build | `/handoff [next-session focus]` |
| ChatGPT | `$handoff [next-session focus]` |
| Pi | `/skill:handoff [next-session focus]` |

Add an optional focus (for example, `finish the migration checks`) to tailor the document for what the next session will do.

## What to expect

- The document is saved to your operating system's temporary directory, not inside your repository.
- Existing artifacts (specs, plans, ADRs, issues, commits, diffs) are referenced by path or URL instead of duplicated. Keep those artifacts accessible to the next session.
- Sensitive information such as API keys, passwords, and personal data is redacted.
- Note the generated file path before ending the original session so you can pass it to the next agent.

