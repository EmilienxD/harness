# Writing for agents

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Write or revise documents that instruct AI agents, such as skills, `AGENTS.md`, `CLAUDE.md`, and agent-facing reference docs, so agents follow them reliably.

## Install

```bash
harness install writing-for-agents
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `writing-for-agents` when creating, auditing, or trimming instructions that an agent reads, especially when an agent skips steps, triggers a skill inconsistently, or gets bogged down by bloated docs.

## How to use it

Unlike most skills in this pack, `writing-for-agents` can also be activated automatically by the agent when a task matches its description, or invoked explicitly:

| Platform | Invocation |
| --- | --- |
| Claude Code | `/writing-for-agents [document or request]` |
| Antigravity | `/writing-for-agents [document or request]` |
| Grok Build | `/writing-for-agents [document or request]` |
| ChatGPT | `$writing-for-agents [document or request]` |
| Pi | `/skill:writing-for-agents [document or request]` |

Example: `/writing-for-agents revise the review skill to cover database changes`.

## What to expect

- Guides context pointers (trigger wording), information hierarchy, progressive disclosure, co-location, completion criteria, leading words, and pruning stale or redundant instructions.
- When working on a skill, it also loads its companion reference (`SKILL-MECHANICS.md`) for frontmatter, invocation choices, and router skills.
- Give the agent the task that should trigger the document and what "done" looks like so it can sharpen the trigger and completion criteria accurately.

