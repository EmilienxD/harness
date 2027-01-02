# Enable desktop notification

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Turn on desktop notifications for the current session so you get notified whenever a turn finishes, without making a model call. Unrelated, new, forked, and child subagent conversations stay off by default.

## Install

```bash
harness install enable-desktop-notification
```

Add `--platform claude`, `--platform chatgpt`, `--platform pi`, `--platform antigravity`, or `--platform grok` (alias `cursor`) as needed, and `--scope user` to install for your user profile. See [installation and scope](../../getting-started.md).

- **Pi:** After installing, run `/reload` and approve the resources.
- **Antigravity:** Start a new session after installing so the hooks are loaded.
- **Grok Build:** Run `/hooks-trust` in the Terminal UI for project hooks, and start a new session or reload so the hooks are loaded.

## Usage

| Agent | Enable for current session | Disable |
| --- | --- | --- |
| Claude Code | `/enable-desktop-notification` | `/enable-desktop-notification --disable` |
| ChatGPT/Codex | `/enable-desktop-notification` or `$enable-desktop-notification` | append `--disable` |
| Pi | `/enable-desktop-notification` | `/enable-desktop-notification --disable` |
| Antigravity | `/enable-desktop-notification` | `/enable-desktop-notification --disable` |
| Grok Build | `/enable-desktop-notification` or `@enable-desktop-notification` | append `--disable` |

Each completed turn displays the beginning of the session title (Claude's AI title, Codex's saved thread name, Pi's native session name, or Antigravity's and Grok Build's workspace name with session/conversation ID fallback) and a preview of the final response, or a short status/error fallback when unavailable. The setting persists when you resume the session.

## Platform behavior

- **Pi:** Stores the preference in the native session across tree navigation and reload. New and forked sessions start disabled. Notifications fire once at final settlement after automatic continuations, with explicit status text for errors and aborts. Delivery failures leave the turn complete and show a diagnostic.
- **Antigravity:** Notifications fire only when the top-level conversation reaches final settlement, skipping subagents, custom-hook terminations, and turns with background tasks still running.
- **Grok Build:** Registers `UserPromptSubmit` and `Stop` in `.grok/hooks/harness.json` for the Terminal UI and `beforeSubmitPrompt` and `stop` in `.cursor/hooks.json` for Agents Window. Skips Terminal UI `shutdown` stop events and aborted turns so notifications fire once per finished turn.

## OS requirements

Uses native desktop notification tools:

- **Windows:** PowerShell toast notifications
- **macOS:** `osascript`
- **Linux:** `notify-send` (install it if missing)

A local desktop notification service with OS notifications enabled is required. Per-session opt-in state is stored under `$HARNESS_STATE_DIR/desktop-notification/` (default `~/.harness/desktop-notification/`).
