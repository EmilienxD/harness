# Next decision

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Work through a plan's open decisions one at a time, with four focused options and a clear recommendation in each round.

## Install

```bash
harness install next-decision
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `next-decision` when a plan or design has several unresolved questions and you want to settle them sequentially instead of answering a long wall of questions at once.

- Use **`next-decision`** to move *forward* through open choices in a plan.
- Use [`decisions`](./decisions.md) to look *back* and flag low-confidence choices already made.
- Use [`stop-overthinking`](./stop-overthinking.md) to cut analysis short and get a direct recommendation on whether to proceed.

## How to use it

`next-decision` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/next-decision [plan or topic]` |
| Antigravity | `/next-decision [plan or topic]` |
| Grok Build | `/next-decision [plan or topic]` |
| ChatGPT | `$next-decision [plan or topic]` |
| Pi | `/skill:next-decision [plan or topic]` |

Point to an existing plan file (for example, `docs/api-migration-plan.md`) if you want your answers written into it as you go.

## What to expect

Each round:

1. Picks the highest-impact open choice whose prerequisites are already settled.
2. Presents the four strongest distinct options.
3. Recommends one option with a concise reason.
4. Stops and waits for your choice.

Facts the agent can look up directly from the codebase or context are resolved first rather than put to you as decisions. After you choose, the agent records the answer (and updates the plan file if one was provided), then moves to the next open decision until none remain.

