# Resolving merge conflicts

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install resolving-merge-conflicts`. See [installation and scope](../../getting-started.md).

## When to use

Use `resolving-merge-conflicts` while a Git merge or rebase is stopped on unresolved conflicts. It is intended to resolve every conflict and finish the operation, including its commits.

The agent may invoke this skill automatically when it encounters unresolved conflicts, or you can invoke it explicitly.

## Invocation

State the merge or rebase goal if it is not obvious from history.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/resolving-merge-conflicts [context]` |
| ChatGPT | `$resolving-merge-conflicts [context]` |
| Pi | `/skill:resolving-merge-conflicts [context]` |
| Antigravity | `/resolving-merge-conflicts [context]` |
| Grok Build | `/resolving-merge-conflicts [context]` |

## What happens

The agent checks Git state, conflicting files, commits, and relevant issues or pull requests. It resolves each hunk according to both sides' intent (noting trade-offs where incompatible), runs project checks, stages results, and finishes the merge or continues the rebase through all commits. It does not abort the operation.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. Requires an in-progress Git merge or rebase and your repository's validation tools. The package installs no project configuration. Running it modifies conflicted files and Git history.

## Example

After `git rebase main` stops, use `/resolving-merge-conflicts Preserve the new authentication flow while rebasing billing`.
