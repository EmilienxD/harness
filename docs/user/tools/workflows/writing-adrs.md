# Writing ADRs

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install writing-adrs`. See [installation and scope](../../getting-started.md).

## When to use

Use `writing-adrs` when a task creates an architectural decision record (ADR) or updates a recorded decision. Agents may invoke it automatically for ADR authoring, or you can invoke it explicitly once a decision is settled.

To read every existing ADR before starting work, use [read-all-adrs](read-all-adrs.md).

## Invocation

Provide the agreed behavior, values, limits, and trade-offs. The skill does not make unsettled product decisions on its own.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/writing-adrs [decision or ADR path]` |
| ChatGPT | `$writing-adrs [decision or ADR path]` |
| Pi | `/skill:writing-adrs [decision or ADR path]` |
| Antigravity | `/writing-adrs [decision or ADR path]` |
| Grok Build | `/writing-adrs [decision or ADR path]` |

## What happens

The agent writes a concise decision contract: the decision first, exact values and rules, accepted trade-offs, and references to related ADRs. It avoids implementation identifiers, file paths inside the ADR body, and verification claims.

When an agreed decision changes or reverses, the agent updates the existing ADR in place, removes outdated rules, and updates affected related ADRs and index entries. A distinct new decision gets a new numbered ADR.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. ADRs live under `docs/adr/NNNN-kebab-case-title.md` with an index table in `docs/adr/README.md`. The package installs the authoring skill, not a template in the target project.

## Example

Ask the agent to “use writing-adrs to record our agreed cache expiry policy” once the expiry values and failure behavior are decided.
