# Agent launcher

Platforms: **Claude Code, ChatGPT**.

Install with `harness install agent-launcher`. See [Get started](../../getting-started.md) for provider and scope options.

## When to use it

Launch Claude Code or Codex with repeatable project-specific settings. Keep your usual launch commands short.

## Use it

Run `cch` for Claude Code or `cxh` for Codex. Run `cch --hns-init` or `cxh --hns-init` from a project to create its starter configuration. Review the generated settings before launching an agent. Use `/extend-claude-system-prompt` in Claude Code when you want help updating its extra instructions. The launcher searches from your working directory up to the nearest Git root for project settings.

Install and authenticate the underlying agent first.

## Antigravity: local preview

The published runtime still installs only `cch` and `cxh`. From this checkout,
use its installer and local runtime to try `agh`:

```bash
uv run harness --local . install agent-launcher --platform antigravity --root <project-directory>
```

For user scope, use `--scope user` instead of `--root`, then run
`agh --hns-init` at each project root. Initialization never replaces your files.
Review the Python configuration before running it: like the other launchers,
`agh` executes the nearest project's `.harness/agent-launcher/config.py` and
refuses to start if none exists within the nearest Git root.

Edit `.harness/agent-launcher/antigravity/config.toml` to set the native
session options `model` (an installed model name) and/or `effort`, for example:

```toml
effort = "medium"
```

Leave it empty to pass all arguments to your installed `agy` unchanged.
`agh --hns-render-settings` shows what would be added. If a flag is set in
the project, remove it there before supplying the same flag on the command line.
A custom `configure()` can supply `antigravity=LaunchOptions(settings={...})`
instead of the TOML file (not merged); `COMMANDS["antigravity"]` can select an
executable. Existing two-provider Python configurations need no edits.
Prompts and file references are passed verbatim. No system prompt, permissions,
credentials, MCP servers, native settings files or global preferences are installed.

`agh --help`, `agh --version` and native subcommands pass through without
the project flags. For an ACP host, prefer native `agy acp`; `agh acp` also
forwards stdio without injecting interactive flags. The launcher does not
register or track transcripts: hosts that identify native launches by the
executable name may not recognize the wrapper. With `agy` 1.6.6, the ACP help
advertises neither `--model`, `--effort` nor the ordinary CLI's `--settings`.
See Google's [CLI reference](https://antigravity.google/docs/cli/reference/)
and [CLI changelog](https://antigravity.google/docs/changelog/?tab=cli).

**Release gate:** once the runtime is in a fetchable upstream commit, pin the
shared `uv-tool` action in `harness.toml` to that full SHA, change Antigravity
from local preview to supported, bump the catalogue version, and repeat the
isolated installer and real ACP checks **without** `--local`. Until then,
ordinary Antigravity installation is intentionally refused.
