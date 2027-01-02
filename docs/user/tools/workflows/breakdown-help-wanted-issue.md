# Break down a help wanted issue

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install breakdown-help-wanted-issue`. See [installation and scope](../../getting-started.md).

## When to use

Use `breakdown-help-wanted-issue` when a request or issue is unclear and you want to agree on the actual solution before drafting issues or writing code.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

Pass a description, spec path, issue number, or GitHub URL. With no argument, it looks up the oldest open GitHub issue labeled `[AI]-help-wanted`.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/breakdown-help-wanted-issue [request]` |
| ChatGPT | `$breakdown-help-wanted-issue [request]` |
| Pi | `/skill:breakdown-help-wanted-issue [request]` |
| Antigravity | `/breakdown-help-wanted-issue [request]` |
| Grok Build | `/breakdown-help-wanted-issue [request]` |

## What happens

The agent reads the request and relevant references, checks project context, explains the underlying problem and current behavior, and recommends a concrete scope and success criteria. It asks about unresolved choices and waits until you confirm shared understanding. The output is a short agreed summary; it does not implement changes or publish issues.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. `git` and authenticated `gh` are required for the default `[AI]-help-wanted` issue lookup and reading GitHub issues. If no issue is found or the lookup fails, provide the request directly. The package installs no project files or configuration.

## Example

`/breakdown-help-wanted-issue #42` explores that issue with you and stops once you agree on the solution.
