# TODO(HITL)

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Mark deferred code work that needs a human decision with `TODO(HITL)` comments, then investigate and resolve them deliberately one at a time.

## Install

```bash
harness install todo-hitl
```

This package installs two developer-invoked skills: `mark-as-todo-hitl` and `address-todo-hitl`. See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

- Use **`mark-as-todo-hitl`** when you hit a choice or piece of work that must wait for human input and you want to leave a searchable marker without changing behavior.
- Use **`address-todo-hitl`** when you are ready to inspect a marker, agree on a fix, and implement it.

## How to use it

Both skills are developer-invoked only.

| Platform | Mark deferred work | Resolve deferred work |
| --- | --- | --- |
| Claude Code | `/mark-as-todo-hitl [deferred work]` | `/address-todo-hitl [marker or scope]` |
| Antigravity | `/mark-as-todo-hitl [deferred work]` | `/address-todo-hitl [marker or scope]` |
| Grok Build | `/mark-as-todo-hitl [deferred work]` | `/address-todo-hitl [marker or scope]` |
| ChatGPT | `$mark-as-todo-hitl [deferred work]` | `$address-todo-hitl [marker or scope]` |
| Pi | `/skill:mark-as-todo-hitl [deferred work]` | `/skill:address-todo-hitl [marker or scope]` |

## What to expect

- **`mark-as-todo-hitl`** adds the shortest useful comment in the language's native syntax (for example, `TODO(HITL): choose the retention period`) at the relevant location and makes no other code changes. If the target or task is ambiguous, it asks one clarifying question.
- **`address-todo-hitl`** finds the most important `TODO(HITL)` marker by impact, risk, and how much work it unblocks (or focuses on the marker/scope you specify). It reads surrounding code, callers, tests, and local docs, then recommends a concrete resolution and waits for your agreement before changing any code.
- After implementation and verification, it removes the marker only once the work is complete, then asks if you want to move on to the next remaining marker (if any).

