# Setup command aliases

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Add or modify persistent shell command aliases across PowerShell, Bash, and Zsh.

## Install

```bash
harness install setup-command-aliases
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `setup-command-aliases` when you want a quick shell shortcut (for example, `gs` for `git status` or `ll` for `ls -la`) added safely without overwriting existing config or clobbering an existing alias.

## How to use it

`setup-command-aliases` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/setup-command-aliases [alias request]` |
| Antigravity | `/setup-command-aliases [alias request]` |
| Grok Build | `/setup-command-aliases [alias request]` |
| ChatGPT | `$setup-command-aliases [alias request]` |
| Pi | `/skill:setup-command-aliases [alias request]` |

Example: `/setup-command-aliases add gs for git status`.

## Supported shells and files

- **Windows:** PowerShell (`$PROFILE`) and, for cross-platform requests, Git Bash (`~/.bashrc`). CMD is not supported.
- **macOS / Linux:** Bash (`~/.bash_aliases` preferred if both exist, otherwise `~/.bashrc`) and Zsh (`~/.zshrc`).

For `gs` mapped to `git status`:

- **PowerShell:** `function gs { git status $args }` (forwards arguments)
- **Bash / Zsh:** `alias gs='git status'` (single-quoted to avoid premature expansion)

## What to expect

The agent reads your existing config file, checks for duplicates (asking before replacing an existing alias), verifies the target command is installed and supports the requested options, and appends the new definition while keeping existing content intact. Reload your profile (`. $PROFILE`, `source ~/.bashrc`, or `source ~/.zshrc`) or open a new terminal to use the alias.

