# Guards

Guards are lifecycle hooks and Pi guard extensions that check agent actions before or after they run. Install a guard, then restart your agent (or run `/reload` in Pi) so it loads the registration.

Run the interactive catalogue from your project directory:

```bash
uvx --from "git+https://github.com/EmilienxD/harness" harness
```

For a scripted project install, use `harness install command-guard no-new-documents`. Add `--platform claude`, `--platform chatgpt`, `--platform pi`, `--platform antigravity`, or `--platform grok` (alias `cursor`) to target specific providers. Use `--scope user` for a user installation and `--root <path>` to target another project.

Installed starter policies are preserved when you upgrade.

## Cross-provider guards

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`command-guard`](guards/command-guard.md) | Hook (hooks + Pi extension) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Denies configured dangerous Bash and PowerShell commands before execution |
| [`no-new-documents`](guards/no-new-documents.md) | Hook + Skill (2 skills) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Routes new files in configured documentation directories through user-approved drafts |
| [`prefer-fewer-comments`](guards/prefer-fewer-comments.md) | Hook (hooks + Pi extension) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Advisory comment and docstring budgets over newly written code commentary |
| [`usage-limit-wait`](guards/usage-limit-wait.md) | Hook | Claude Code, ChatGPT | Pauses the session until an exhausted Claude or ChatGPT subscription usage window resets |

## Pi guard extensions

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`exclude-unwanted-tools`](guards/exclude-unwanted-tools.md) | Pi extension | Pi | Removes `powershell`, `codemode`, `find`, `grep`, and `ls` from Pi's tool registry |
| [`slash-command-guard`](guards/slash-command-guard.md) | Pi extension | Pi | Rejects unknown leading slash commands in Pi before they reach the model |

## Configure guard policies

Editable policies live at `.harness/guards/<package>.toml` for a project or `~/.harness/guards/<package>.toml` for user scope. Every policy starts with `version = 1`. User rules load first and project rules follow. Ordered exclusions or exemptions can override earlier matches. The `.claude/`, `.codex/`, `.agents/`, `.grok/`, and `.cursor/` folders contain provider hook registrations and executables, not these policies.

The `usage-limit-wait`, `exclude-unwanted-tools`, and `slash-command-guard` packages do not use a TOML starter policy.

Guards help prevent common mistakes in supported tool calls. They are not security sandboxes. In the Grok Build Terminal UI, run `/hooks-trust` to approve project hooks; `usage-limit-wait` is not supported for Grok Build. Looking for Aboard or Pi UI extensions instead? See [Extensions](extensions.md).
