# Setup help

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install setup-help`. See [installation and scope](../../getting-started.md).

## When to use

Use `setup-help` when you want to install, configure, or get something working with one clear, verified action at a time.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

Give the target system and any current screen or setup state you can describe.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/setup-help [what to set up]` |
| ChatGPT | `$setup-help [what to set up]` |
| Pi | `/skill:setup-help [what to set up]` |
| Antigravity | `/setup-help [what to set up]` |
| Grok Build | `/setup-help [what to set up]` |

## What happens

The agent builds a complete checklist from your outline, project docs, the current screen, and prerequisites. Every reply gives one coherent current step with the values needed to complete it, followed by a divider and a short numbered **Still remaining** list (never more than eight headline items). When you finish a step, the next moves into focus. Newly discovered requirements are added to the checklist immediately.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The package installs only the skill and adds no project configuration. Actual commands, files, accounts, and prerequisites depend on the setup task.

## Example

`/setup-help Configure this project's development environment on Windows` starts with the first required action and shows what remains.
