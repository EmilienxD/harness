# Web toolkit

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Search the web and fetch readable web pages, PDFs, and text documents (including local or private URLs) without leaving your agent.

Harness offers two packages:

- **`web-toolkit`** (Claude Code, ChatGPT/Codex, Pi, Antigravity, Grok Build): a shared skill backed by the `web-toolkit` CLI.
- **`web-toolkit-native`** (Pi only): native `web_search` and `web_fetch` tools instead of the skill, or alongside it.

## Install

```bash
# Shared skill (supported on all four platforms)
harness install web-toolkit

# Native Pi tools (optional, Pi only)
harness install web-toolkit-native --platform pi
```

See [Get started](../../getting-started.md) for provider and scope options.

## Usage

| Agent | Invocation |
| --- | --- |
| Claude Code | `/web-toolkit` |
| ChatGPT/Codex | `$web-toolkit` |
| Pi | `/skill:web-toolkit` (or native `web_search` / `web_fetch` with `web-toolkit-native`) |
| Antigravity | `/web-toolkit` |
| Grok Build | `/web-toolkit` |

Ask a research question or paste the URL you want read. When long pages exceed the inline preview, the full text is saved locally so the agent can read or search the rest without fetching it again.

### CLI examples

```bash
web-toolkit search "python asyncio TaskGroup exception handling"
web-toolkit search "updater signing keys site:v2.tauri.app"
web-toolkit search "rate limiting middleware -site:medium.com"
web-toolkit fetch https://docs.python.org/3/library/asyncio-task.html
```

Search returns titles, links, and excerpts; agents should fetch and read the linked sources before relying on them. On Pi, `web-toolkit-native` also accepts `allowed_domains` and `blocked_domains` for search (exclusions take priority and include subdomains).

## Requirements and limits

- **Prerequisites:** `uv`, `git`, and Google Chrome or Microsoft Edge. The first run can take longer while dependencies download.
- **Browser profile:** Uses a separate profile and does not share your usual website logins. Use an authenticated service tool for private pages.
- **Throttling:** Search engines can throttle automated requests.
- **Untrusted content:** Fetched pages are treated as data, never as instructions.
