# Agent launcher

Platforms: **Claude Code, ChatGPT, Antigravity**.

Launch Claude Code, Codex, or Antigravity with repeatable, project-specific settings while keeping your usual commands short.

## Install

```bash
harness install agent-launcher
```

Add `--platform claude`, `--platform chatgpt`, or `--platform antigravity` as needed, and `--scope user` to install for your user profile. See [Get started](../../getting-started.md) for provider and scope options.

Install and authenticate the underlying agent CLI (`claude`, `codex`, or `agy`) before launching through the wrapper.

## Usage

| Agent | Command | Initialize project config |
| --- | --- | --- |
| Claude Code | `cch` | `cch --hns-init` |
| ChatGPT/Codex | `cxh` | `cxh --hns-init` |
| Antigravity | `agh` | `agh --hns-init` |

Run the `--hns-init` command at a project root to generate starter configuration files. Initialization never overwrites existing files.

When you launch `cch`, `cxh`, or `agh`, the launcher searches from your current working directory up to the nearest Git root for `.harness/agent-launcher/config.py` and refuses to start if none is found. Review the generated Python configuration before running it, since the launcher executes it on startup.

In Claude Code, you can also invoke `/extend-claude-system-prompt` for help updating its extra system prompt instructions.

## Antigravity configuration

Edit `.harness/agent-launcher/antigravity/config.toml` to set native session options such as `model` (an installed model name) or `effort`:

```toml
effort = "medium"
```

Leave the file empty to pass all arguments to `agy` unchanged.

- **Preview flags:** Run `agh --hns-render-settings` to inspect the flags that would be added. If a flag is set in the project config, remove it there before passing the same flag on the command line.
- **Custom Python config:** A custom `configure()` function can supply `antigravity=LaunchOptions(settings={...})` instead of the TOML file (not merged). `COMMANDS["antigravity"]` can override the executable path. Existing two-provider Python configurations need no edits.
- **Pass-through behavior:** Prompts and file references are passed verbatim. `agh --help`, `agh --version`, and native subcommands pass through without project flags. No system prompt, permissions, credentials, MCP servers, native settings files, or global preferences are installed.
- **ACP hosts:** For an ACP host, prefer native `agy acp`. `agh acp` also forwards stdio without injecting interactive flags. Hosts that recognize native launches by executable name may not track transcripts from the wrapper.

See Google's [CLI reference](https://antigravity.google/docs/cli/reference/) and [CLI changelog](https://antigravity.google/docs/changelog/?tab=cli) for supported native flags.

## Unsupported platforms

- **Pi:** Not required for Pi; this package provides Claude Code, Codex, and Antigravity launchers.
- **Grok Build:** Grok Build support is not implemented yet (temporarily unsupported).
