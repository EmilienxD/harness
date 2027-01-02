# Websearch

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install websearch`. See [installation and scope](../../getting-started.md).

## When to use

Use `websearch` when you need current external documentation or a concise, source-backed answer to a research question. It is a read-only workflow apart from maintaining its source index.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

You can name preferred search tools. Otherwise the skill defaults to the Context7 CLI for library documentation, supplemented by your agent's available web search and page-fetching tools.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/websearch [question]` |
| ChatGPT | `$websearch [question]` |
| Pi | `/skill:websearch [question]` |
| Antigravity | `/websearch [question]` |
| Grok Build | `/websearch [question]` |

## What happens

Before searching, the agent reads the installed source index and checks relevant known sources. It researches the question, returns a concise synthesis with citations and uncertainty noted where needed, and saves only relevant, trusted sources back to the index for future sessions.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. The package installs a user-editable starter index at `.harness/websearch/INDEX.md` (project scope) or `~/.harness/websearch/INDEX.md` (user scope), shared across all providers. Research uses the project index when present and otherwise the home index.

Fresh research requires network access and a working search tool; the default Context7 commands run through `npx`. Missing web access is reported as a coverage gap. Source code stays unchanged.

## Example

`/websearch What changed in the latest version of our database driver?` returns a cited answer grounded in current sources.
