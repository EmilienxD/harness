# Handoff grilling

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Write a detailed, self-contained handoff document that preserves the decisions, rationale, rejected alternatives, and evidence from a `grill-me` design session.

## Install

```bash
harness install handoff-grilling
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `handoff-grilling` when a deep design interview (`grill-me`) needs to continue in another session without losing *why* choices were made.

- Use **`handoff-grilling`** when completeness and the full reasoning trail matter.
- Use [`handoff`](./handoff.md) when a compact continuation summary is enough.

## How to use it

`handoff-grilling` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/handoff-grilling [next-session focus]` |
| Antigravity | `/handoff-grilling [next-session focus]` |
| Grok Build | `/handoff-grilling [next-session focus]` |
| ChatGPT | `$handoff-grilling [next-session focus]` |
| Pi | `/skill:handoff-grilling [next-session focus]` |

Add an optional focus to highlight what the next session should tackle first without omitting the rest of the record.

## What to expect

- Saved to your operating system's temporary directory, not your repository.
- Includes the initial request verbatim, every decision reached (with rationale, tradeoffs, rejected alternatives, and who chose it), open questions, supporting evidence, referenced paths/URLs, scope boundaries, and exact next steps.
- Clearly separates confirmed facts, developer decisions, accepted recommendations, and unverified inferences.
- Preserves existing artifacts by path or URL instead of pasting their full contents.
- Redacts secrets and credentials. If a secret appeared in the initial request itself, only that value is replaced with a redaction marker and noted explicitly.

