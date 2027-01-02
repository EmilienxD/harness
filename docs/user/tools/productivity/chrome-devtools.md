# Chrome DevTools

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

> **External tool:** Chrome DevTools is an external tool created by Google (Chrome DevTools team) ([`ChromeDevTools/chrome-devtools-mcp`](https://github.com/ChromeDevTools/chrome-devtools-mcp), Apache-2.0). It is included in the Harness catalogue for convenience and is not authored by Harness.

Give your agent direct browser automation and debugging through Google's `chrome-devtools` CLI for inspecting live pages, clicking and filling forms, reading console and network logs, taking screenshots, and running performance traces.

This optional integration installs Google's `chrome-devtools-mcp` npm package (currently `1.11.0`) along with its matching `chrome-devtools-cli` skill. It uses shell commands and adds no MCP server configuration or native browser tools.

## Prerequisites

- **Node.js** `^20.19.0`, `^22.12.0`, or `>=23`
- **npm**
- **Google Chrome**

The CLI is maintained by Google and marked experimental upstream.

## Install

```bash
harness install chrome-devtools --platform pi
# Also supports --platform claude, --platform chatgpt, --platform antigravity, --platform grok, and --scope user.
```

See [installation and scope](../../getting-started.md) for general options. After installing, restart your agent (or run `/reload` in Pi) to discover the skill.

## Usage

| Agent | Invocation |
| --- | --- |
| Claude Code | `/chrome-devtools-cli` |
| ChatGPT/Codex | `$chrome-devtools-cli` |
| Pi | `/skill:chrome-devtools-cli` |
| Antigravity | `/chrome-devtools-cli` |
| Grok Build | `/chrome-devtools-cli` |

The agent can also select the skill automatically when you ask for browser work.

## Managing the browser daemon

The first browser command starts the upstream daemon automatically and keeps pages open across commands.

```bash
chrome-devtools list_pages   # Inspect open pages
chrome-devtools stop         # Stop the daemon when finished
```

Browser profiles, daemon state, and telemetry settings are owned by the upstream package. See the [upstream CLI documentation](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/a878bcad39584337e055778353246820deafa7c0/docs/cli.md) for connection and browser options.
