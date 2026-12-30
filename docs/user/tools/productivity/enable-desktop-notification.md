# Enable desktop notification

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Install with `harness install enable-desktop-notification`. See [installation and scope](../../getting-started.md).

`/enable-desktop-notification` enables desktop notifications for the current Claude Code, Codex, Pi, or Antigravity session without a model call. Each completed turn displays the beginning of the session title (Claude's `aiTitle`, Codex's saved thread name, Pi's native session name, or Antigravity's workspace name with the conversation ID as fallback) and a preview of the final response (or an honest status/error fallback). The setting survives session resume. Unrelated, new, forked, and child subagent conversations stay off.

Add `--disable` to turn it off. Codex also accepts `$enable-desktop-notification`. Uses native Windows PowerShell toasts, macOS `osascript`, or Linux `notify-send` (install it if missing). A local desktop notification service and enabled OS notifications are required. Claude/Codex state lives under `~/.harness/desktop-notification/` or `$HARNESS_STATE_DIR/desktop-notification/`.

Pi stores its preference in the native session, across tree navigation and reload, and starts new/forked sessions disabled. Pi notifies once at final settlement, after automatic continuations. Errors and aborts get explicit status text. Delivery failures leave the turn complete and display a diagnostic. Install with `harness install enable-desktop-notification --platform pi`, then `/reload` and approve the resources.

## Antigravity usage

Install with `harness install enable-desktop-notification --platform antigravity` (project `.agents/hooks.json` + `.agents/skills/` or user `~/.gemini/config/hooks.json` + `~/.gemini/config/skills/`), then start a new session. Antigravity intercepts `/enable-desktop-notification` and `/enable-desktop-notification --disable` in a native `PreInvocation` hook (`terminationBehavior: "terminate"`, verified at zero model turns on `agy 1.6.6` ACP) and stores per-conversation opt-in state separately under `~/.harness/desktop-notification/antigravity/` (or `$HARNESS_STATE_DIR/desktop-notification/antigravity/`). On `Stop`, notifications fire once only at final top-level settlement (`fullyIdle: true`, `conversationId == rootConversationId`, skipping custom-hook terminations, subagents, and turns with running background tasks). Final response previews are read from the bounded tail of `transcriptPath` (`PLANNER_RESPONSE` entries) without retaining transcripts, falling back to `"Turn completed."`, `"Turn canceled."`, or `"Turn failed: ..."` when unavailable or terminated abnormally. Live acceptance has been verified on Windows (`powershell.exe` toast backend); macOS (`osascript`) and Linux (`notify-send`) reuse the shared `desktop_notification.py` adapters and remain statically validated on Windows.
