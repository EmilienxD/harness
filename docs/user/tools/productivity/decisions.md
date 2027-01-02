# Decisions

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Review choices already made in the current conversation and surface only the important ones where confidence remains low.

## Install

```bash
harness install decisions
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Run `decisions` after an implementation task or design discussion to catch shaky assumptions before moving on.

- Use **`decisions`** to look *back* at choices already made.
- Use [`next-decision`](./next-decision.md) to work *forward* through unresolved choices in a plan, one at a time.
- Use [`stop-overthinking`](./stop-overthinking.md) when analysis has stalled and you want a short, practical call on what to do next.

## How to use it

`decisions` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/decisions [focus]` |
| Antigravity | `/decisions [focus]` |
| Grok Build | `/decisions [focus]` |
| ChatGPT | `$decisions [focus]` |
| Pi | `/skill:decisions [focus]` |

Add an optional focus (for example, `database migration`) to narrow the review.

## What to expect

- For each low-confidence decision where a materially better option may exist, the agent states the decision, why it is uncertain, and the strongest alternative.
- Clear, settled choices are omitted. If no meaningful uncertainty remains, the agent says so.
- The review only covers what is visible in the current conversation. Provide a plan, decision record, or transcript if the choices you want reviewed happened elsewhere.

