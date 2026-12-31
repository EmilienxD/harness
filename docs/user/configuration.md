# Configuration

Install only the tools you need. Most skills work as soon as you install them. Choose project scope for one repository. Choose user scope for tools you want across projects. Use the relevant [tool guide](index.md) for tool-specific options. Keep access codes, API keys, and other secrets out of version control.

## Choose a provider and scope

```bash
harness install grill-me-in-cloud --platform pi
harness install audit --platform antigravity
harness install command-guard --platform claude --scope user
harness install subagents --platform chatgpt --root <project-directory>
```

- Replace the tool name with the package you want.
- Use `--platform claude`, `--platform chatgpt`, `--platform pi`, or `--platform antigravity` to select your agent.
- Without a platform option, installer commands select Claude Code and ChatGPT.
- Use `--dry-run` to preview changes.
- Restart your agent (or start a new Antigravity session) after installation. In Pi, you can use `/reload` instead.

## Installation roots and shared ownership

Each provider uses its native skill and configuration roots:

| Provider | Project skills | User skills | Config / hooks |
| --- | --- | --- | --- |
| Claude Code (`claude`) | `.claude/skills/` | `~/.claude/skills/` | `.claude/settings.json`, `~/.claude/settings.json` |
| ChatGPT / Codex (`chatgpt`) | `.agents/skills/` | `~/.agents/skills/` | `.codex/hooks.json`, `~/.codex/hooks.json` |
| Pi (`pi`) | `.pi/skills/` | `~/.pi/agent/skills/` (or `$PI_CODING_AGENT_DIR/skills/`) | `.pi/settings.json`, `~/.pi/agent/settings.json` |
| Antigravity (`antigravity`) | `.agents/skills/` | `~/.gemini/config/skills/` | `.agents/hooks.json`, `~/.gemini/config/hooks.json` |

At project scope, Codex (`chatgpt`) and Antigravity (`antigravity`) share `.agents/skills/` (and Claude Code can also link there with `--skill-mode symlink`). Harness tracks receipt ownership per provider: installing both providers shares the skill files without writing Codex-only `agents/openai.yaml` metadata for Antigravity, refuses to downgrade a shared file from a newer installed version, preserves user-modified starters and files, and removes a shared file only when its last owning provider is uninstalled. `--local` settings files are supported only for Claude Code. Native Antigravity hooks (`command-guard`, `prefer-fewer-comments`, `enable-desktop-notification`, and the [mid-prompt skills preview](tools/productivity/mid-prompt-skills.md)) merge named groups into `.agents/hooks.json` or `~/.gemini/config/hooks.json` while leaving unrelated user hook groups untouched.

## Hosted Grill board

[Grill me in cloud](tools/workflows/grill-me-in-cloud.md) connects to your own private deployment through its bundled CLI (`scripts/grill.py`). Set `HARNESS_GRILL_URL` to your deployment URL in the environment that launches the agent, and set `HARNESS_GRILL_CODE` to your deployment's four-digit access code. Aboard is not required. Never use another user's private deployment address.

Private project settings (`.harness/config.local.json`) take priority over shared project settings (`.harness/config.json`, URL only), personal settings (`~/.harness/config.json` or `$HARNESS_STATE_DIR/config.json`), and environment variables. The address and code can come from different settings. If the connection is unexpected, check for older private overrides. Shared project settings can supply the address, but not the private code.

## Agent launches

[Agent launcher](tools/productivity/agent-launcher.md) shares one user-installed
runtime across its provider and project receipts. Project installations lay down
editable starters in `.harness/agent-launcher/`; user installations require a
separate `--hns-init` per project. Antigravity's `agh` currently requires an
explicit `--local` checkout. It installs no Antigravity skill or native preferences.

The ordinary [Subagents](tools/productivity/subagents.md) catalogue lets you choose the provider, model, effort, and working directory for delegated work. Ask for interactive mode when you want a visible child conversation. Ask for automatic mode when the work should run in the background and return a result. Launch settings use the first available configuration at project scope, then user scope, then built-in defaults. They are not merged.

The [installed Subagents candidate](tools/productivity/subagents.md#installed-candidate-discussion-or-background-worker)
uses invitations for interactive discussions and a receipt-bound persistent runtime
for explicitly requested workers. Its isolated local catalogue binds the built wheel
by SHA-256, not the old Git pin. Project and user installations use the roots above;
the preview's Pi skills are declared in its native npm package. The Antigravity layout
is available to inspect, but authenticated pairing and work are not certified.
Do not point a preview at shared uv tools, installer receipts, personal homes or live projects.

[Aboard](tools/extensions/aboard.md) has separate VS Code settings for its panel and Auto Run.

## Guard policies

Install a guard, then customize its installed policy if your repository needs different rules. Command Guard includes starter rules for common dangerous commands. Harness preserves your policy edits during upgrades. Start the agent in the project where you configured the policy.

Guards help prevent mistakes in supported tool calls. They are not security sandboxes.

See [Guards and extensions](tools/guards-and-extensions.md) to choose a guard.

## Update or remove tools

```bash
harness list
harness upgrade
harness uninstall command-guard
```

Use the same provider and scope options you used for installation. Harness manages its installed components and leaves unrelated agent settings alone. Review any preservation messages about files you customized. Your agent still manages its own sign-in and model access.
