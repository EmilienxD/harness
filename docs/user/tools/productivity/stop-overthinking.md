# Stop overthinking

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Cut through analysis paralysis with a short, practical go/no-go call and clear next steps.

## Install

```bash
harness install stop-overthinking
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `stop-overthinking` after the main options and risks are already in the conversation, when further analysis is no longer changing the decision.

- Use **`stop-overthinking`** for a quick, pragmatic call and next action.
- Use [`decisions`](./decisions.md) to review choices already made and surface low-confidence ones.
- Use [`next-decision`](./next-decision.md) to work through unresolved plan choices one at a time.

## How to use it

`stop-overthinking` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/stop-overthinking [decision or question]` |
| Antigravity | `/stop-overthinking [decision or question]` |
| Grok Build | `/stop-overthinking [decision or question]` |
| ChatGPT | `$stop-overthinking [decision or question]` |
| Pi | `/skill:stop-overthinking [decision or question]` |

Add the decision if it is not obvious from the conversation (for example, `ship this release?`).

## What to expect

The agent flags any critical or serious blocker. Otherwise, it says you are good to proceed and gives concise next steps in plain English without reopening every tradeoff.

