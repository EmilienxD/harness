# Configuration

Install only the tools you need. Most skills work as soon as you install them. Choose project scope for one repository. Choose user scope for tools you want across projects. Use the relevant [tool guide](index.md) for tool-specific options. Keep access codes, API keys, and other secrets out of version control.

## Choose a provider and scope

```bash
harness install grill-me-in-cloud --platform pi
harness install audit --platform antigravity
harness install audit --platform grok
harness install command-guard --platform claude --scope user
harness install subagents --platform chatgpt --root <project-directory>
```

- Replace the tool name with the package you want.
- Use `--platform claude`, `--platform chatgpt`, `--platform pi`, `--platform antigravity`, or `--platform grok` (alias `cursor`) to select your agent.
- Without a platform option, installer commands select Claude Code and ChatGPT.
- Use `--dry-run` to preview changes.
- Restart your agent (or start a new Antigravity or Grok Build session) after installation. In Pi, you can use `/reload` instead. In the Grok Build Terminal UI, run `/hooks-trust` to approve project hooks.

## Installation roots and ownership

Each provider uses its native skill and configuration roots:

| Provider | Project skills | User skills | Config / hooks |
| --- | --- | --- | --- |
| Claude Code (`claude`) | `.claude/skills/` | `~/.claude/skills/` | `.claude/settings.json`, `~/.claude/settings.json` |
| ChatGPT / Codex (`chatgpt`) | `.agents/skills/` | `~/.agents/skills/` | `.codex/hooks.json`, `~/.codex/hooks.json` |
| Pi (`pi`) | `.pi/skills/` | `~/.pi/agent/skills/` (or `$PI_CODING_AGENT_DIR/skills/`) | `.pi/settings.json`, `~/.pi/agent/settings.json` |
| Antigravity (`antigravity`) | `.agents/skills/` | `~/.gemini/config/skills/` | `.agents/hooks.json`, `~/.gemini/config/hooks.json` |
| Grok Build (`grok`, alias `cursor`) | `.agents/skills/` | `~/.agents/skills/` | `.grok/hooks/harness.json`, `.cursor/hooks.json` (user: `~/.grok/hooks/harness.json`, `~/.cursor/hooks.json`) |

At project scope, Codex (`chatgpt`), Antigravity (`antigravity`), and Grok Build (`grok`) share `.agents/skills/` (and at user scope, Codex and Grok Build share `~/.agents/skills/`; Claude Code can also link to `.agents/skills/` with `--skill-mode symlink`). Harness manages shared files safely across providers, preserves user-modified starters and files, and removes a shared file only when the last provider using it is uninstalled. `--local` settings files are supported only for Claude Code. Native Antigravity hooks (`command-guard`, `no-new-documents`, `prefer-fewer-comments`, `enable-desktop-notification`, and [`mid-prompt-skills`](tools/productivity/mid-prompt-skills.md)) merge named groups into `.agents/hooks.json` or `~/.gemini/config/hooks.json` while leaving unrelated user hook groups untouched. Grok Build hook installations (`command-guard`, `no-new-documents`, `prefer-fewer-comments`, and `enable-desktop-notification`) write Terminal UI hook registrations to `.grok/hooks/harness.json` (requiring `/hooks-trust` at project scope) and Agents Window registrations to `.cursor/hooks.json`.

## Hosted Grill board

[Grill me in cloud](tools/workflows/grill-me-in-cloud.md) connects directly to your own private board deployment. Set `HARNESS_GRILL_URL` to your deployment URL in the environment that launches the agent, and set `HARNESS_GRILL_CODE` to your deployment's four-digit access code. Aboard is not required. Never use another user's private deployment address.

Private project settings (`.harness/config.local.json`) take priority over shared project settings (`.harness/config.json`, URL only), personal settings (`~/.harness/config.json` or `$HARNESS_STATE_DIR/config.json`), and environment variables. The address and code can come from different settings. If the connection is unexpected, check for older private overrides. Shared project settings can supply the address, but not the private code.

## Agent launches

[Agent launcher](tools/productivity/agent-launcher.md) installs `cch`, `cxh`, and `agh` for your user. Project installations lay down editable starters in `.harness/agent-launcher/`; user installations require a separate `--hns-init` per project.

[Subagents](tools/productivity/subagents.md) installs pairing and worker skills alongside a pinned background runtime with no communication hooks or Pi extensions. If you move your `uv` tool directory, reinstall `subagents` so the skills point to the new executable. Upgrade all installations sharing a runtime together after settling old sessions; [back up old work](tools/productivity/subagents.md#migration-and-recovery) first.

[Aboard](tools/extensions/aboard.md) has separate VS Code settings for its panel and Auto Run.

## Guard policies

Install a guard, then customize its installed policy if your repository needs different rules. Command Guard includes starter rules for common dangerous commands. Harness preserves your policy edits during upgrades. Start the agent in the project where you configured the policy.

Guards help prevent mistakes in supported tool calls. They are not security sandboxes.

See [Guards](tools/guards.md) to choose a guard.

## Update or remove tools

```bash
harness list
harness upgrade
harness uninstall command-guard
```

Use the same provider and scope options you used for installation. Harness manages its installed components and leaves unrelated agent settings alone. Review any preservation messages about files you customized. Your agent still manages its own sign-in and model access.
