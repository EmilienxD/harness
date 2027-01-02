# Grill me

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install grill-me`. See [installation and scope](../../getting-started.md).

## When to use

Use `grill-me` to stress-test a plan or design in your conversation before implementation, especially when several decisions depend on one another.

If you want a persistent visual board with images, diagrams, video previews, and mobile answering, use [grill-me-in-cloud](grill-me-in-cloud.md) instead.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

Give your current proposal and any constraints you already know.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/grill-me [plan or design]` |
| ChatGPT | `$grill-me [plan or design]` |
| Pi | `/skill:grill-me [plan or design]` |
| Antigravity | `/grill-me [plan or design]` |
| Grok Build | `/grill-me [plan or design]` |

## What happens

The agent organizes decisions into a branching tree. Each round asks all questions ready to answer now, with up to four options and a recommendation per question. Your explicit answers settle those questions and uncover dependent ones for later rounds. The agent looks up facts it can find in the project and keeps unanswered questions open. It stops only when the frontier is empty and you confirm shared understanding.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The interview stays entirely in chat and installs no project files, hooks, or external services. Its output is an agreed solution summary, not implementation.

## Example

`/grill-me Our plan to split the API service into two deployments` begins the first decision round.
