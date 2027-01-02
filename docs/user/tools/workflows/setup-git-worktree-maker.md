# Set up a Git worktree maker

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Install with `harness install setup-git-worktree-maker`. See [installation and scope](../../getting-started.md).

## When to use

Use `setup-git-worktree-maker` to create a repeatable, repository-specific command for creating fully initialized Git worktrees. The skill generates that command; it does not create a worktree itself.

This skill is developer-invoked only; agents do not trigger it automatically.

## Invocation

Run from inside a Git working tree. Arguments describe setup needs, not a branch to create.

| Agent | Invocation |
| --- | --- |
| Claude Code | `/setup-git-worktree-maker [setup requirements]` |
| ChatGPT | `$setup-git-worktree-maker [setup requirements]` |
| Pi | `/skill:setup-git-worktree-maker [setup requirements]` |
| Antigravity | `/setup-git-worktree-maker [setup requirements]` |
| Grok Build | `/setup-git-worktree-maker [setup requirements]` |

## What happens

The agent surveys manifests, lockfiles, setup docs, ignored local files, existing helpers, and `.env` paths, identifying secret-bearing files by path only without reading their contents. It proposes the script, copy list, initialization order, command alias, and optional VS Code task, then waits for your approval before writing anything.

The resulting command accepts or prompts for a branch, creates a numbered sibling worktree, copies the approved files, runs setup commands in order, and cleans up state it created if setup fails.

## Prerequisites and limits

Claude Code, ChatGPT, Pi, Antigravity, and Grok Build are supported. Requires Git and a working checkout. The generated script, alias, copied paths, and optional `Create Git Worktree` VS Code task depend on the approved plan. Keep personal authentication and native session state out of copied assets.

## Example

`/setup-git-worktree-maker Copy local app configuration and initialize both Python and JavaScript workspaces` produces a plan for review before implementation.
