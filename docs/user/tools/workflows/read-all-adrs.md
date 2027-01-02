# Read all ADRs

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install read-all-adrs`. See [installation and scope](../../getting-started.md).

## When to use

Use `read-all-adrs` when the current task needs every recorded architectural decision, not just a search result or a summary of one ADR.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

The optional focus gives context for the later discussion; it does not narrow which ADR files are read.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/read-all-adrs [focus]` |
| ChatGPT | `$read-all-adrs [focus]` |
| Pi | `/skill:read-all-adrs [focus]` |
| Antigravity | `/read-all-adrs [focus]` |
| Grok Build | `/read-all-adrs [focus]` |

## What happens

The agent reads every Markdown ADR in the project's `docs/adr/` directory from start to finish so the full decision context informs subsequent work in the conversation.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The project needs its ADRs under `docs/adr/`. Large ADR inventories still require enough model context; any coverage limit is reported rather than claiming an exhaustive read. This is a reading workflow only; use [writing-adrs](writing-adrs.md) to create or update ADRs.

## Example

`/read-all-adrs payment rules` loads all ADRs before discussing a payment-related change.
