# Setup text replacements

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build** (requires **Windows** and **AutoHotkey**).

Add or update always-on, system-wide AutoHotkey text replacements (hotstrings) from a single request.

## Install

```bash
harness install setup-text-replacements
```

See [Get started](../../getting-started.md) for installation scope and platform options.

## When to use it

Use `setup-text-replacements` on Windows when you want a short trigger (for example, `.sig`) to expand immediately into a snippet anywhere you type.

## How to use it

`setup-text-replacements` is developer-invoked only.

| Platform | Invocation |
| --- | --- |
| Claude Code | `/setup-text-replacements [trigger and expansion]` |
| Antigravity | `/setup-text-replacements [trigger and expansion]` |
| Grok Build | `/setup-text-replacements [trigger and expansion]` |
| ChatGPT | `$setup-text-replacements [trigger and expansion]` |
| Pi | `/skill:setup-text-replacements [trigger and expansion]` |

Example: `/setup-text-replacements expand .sig to my signature`.

## What to expect

- Requires Windows and AutoHotkey. On other operating systems or if AutoHotkey is missing, the agent reports the missing requirement instead of editing anything.
- Edits your per-user AutoHotkey startup script (`A_Startup\CodingHotstrings.ahk`).
- Ordinary replacements use `:*:trigger::replacement`, so text expands immediately after you type the last character of the trigger.
- Existing entries are preserved. If a trigger already exists, the agent asks before replacing it.
- After editing, the agent relaunches the script so `#SingleInstance Force` reloads the active hotstrings, and reports if the reload could not be completed.
- Because replacements apply system-wide, choose triggers unlikely to appear during normal typing and test the expansion in a text field after reload.

