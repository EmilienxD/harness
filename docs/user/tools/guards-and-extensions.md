# Guards and extensions

Guards install provider hooks or native Pi extensions. Install one, then restart the selected provider so it reloads the registration. Run the Harness catalogue to choose packages, platforms, and project or user scope:

```bash
uvx --from "git+https://github.com/EmilienxD/harness" harness
```

For a scripted project install, use `harness install command-guard no-new-documents`. Add `--platform claude` or `--platform chatgpt` when needed. For Pi document protection, use `harness install no-new-documents --platform pi`. `--scope user` installs at user scope, and `--root <path>` chooses another project. Use `harness list` to inspect selections and `harness info <name>` for package details.

Installed starter policies are preserved when you upgrade.

| Package | Platforms | Purpose |
| --- | --- | --- |
| [`aboard`](extensions/aboard.md) | Claude Code, ChatGPT, Pi | Aboard VS Code integration for interactive and background agents and Auto Run |
| [`auto`](extensions/auto.md) | Claude Code, ChatGPT, Pi | Routes /auto and /auto --dry to an active Aboard session |
| [`command-guard`](guards/command-guard.md) | Claude Code, ChatGPT, Pi, Antigravity | Guard that denies configured dangerous Bash and PowerShell commands |
| [`exclude-unwanted-tools`](guards/exclude-unwanted-tools.md) | Pi | Exclude powershell, codemode, find, grep, and ls from Pi's tool registry |
| [`no-new-documents`](guards/no-new-documents.md) | Claude Code, ChatGPT, Pi | Cross-platform guard that routes new files in configured documentation directories through user-approved drafts |
| [`prefer-fewer-comments`](guards/prefer-fewer-comments.md) | Claude Code, ChatGPT, Pi, Antigravity | Advisory comment and docstring budgets over newly written commentary, with native Pi mutation snapshots |
| [`redirect-subagents`](guards/redirect-subagents.md) | Claude Code | Redirect Claude Code's built-in Agent tool subagents to alternate providers, avoiding Claude subscription usage |
| [`slash-command-guard`](guards/slash-command-guard.md) | Pi | Reject unknown leading slash commands in Pi before they reach the model |
| [`usage-limit-wait`](guards/usage-limit-wait.md) | Claude Code, ChatGPT | Blocks the session until an exhausted Claude or ChatGPT subscription usage window resets, instead of failing the turn |

## Configure guard policies

Editable policies live at `.harness/guards/<package>.toml` for a project or `~/.harness/guards/<package>.toml` for user scope. All begin with `version = 1`. User rules load first and project rules follow. Ordered exclusions or exemptions can override earlier matches. The `.claude/`, `.codex/`, and `.agents/` folders contain provider hook registration and executables, not these policies.

The `redirect-subagents` and `usage-limit-wait` packages have no TOML starter policy.

Each tool guide owns its policy schema, invocation, examples and provider differences. Open [No New Documents](guards/no-new-documents.md) for draft approval, [comment budgets](guards/prefer-fewer-comments.md) for comment limits, [subagent redirection](guards/redirect-subagents.md) for Claude routing, or [Aboard](extensions/aboard.md) and [Auto](extensions/auto.md) for visible workers and queue control.
