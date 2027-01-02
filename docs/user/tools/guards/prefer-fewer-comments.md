# Prefer Fewer Comments

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Encourage concise comments and docstrings in newly written code.

## When to use it

Use Prefer Fewer Comments when agent-generated explanations are cluttering otherwise readable code. The guard provides feedback only; it never blocks edits. Keep comments that explain non-obvious constraints or important reasoning.

This is a guardrail for supported agent tool calls, not a security sandbox.

## Install

```bash
harness install prefer-fewer-comments
```

Add `--platform pi` for Pi, `--platform antigravity` for Antigravity, `--platform grok` (alias `cursor`) for Grok Build, or choose another provider with the options in [Get started](../../getting-started.md). Restart your agent after installation (in Pi, run `/reload` and approve project resources when prompted; in the Grok Build Terminal UI, run `/hooks-trust` to approve project hooks).

## Configure the policy

The starter policy at `.harness/guards/prefer-fewer-comments.toml` (or `~/.harness/guards/prefer-fewer-comments.toml` for user scope; Pi user scope keeps its editable starter in its support directory) ships commented out so built-in defaults apply until you customize it:

```toml
version = 1

# [limits]
# max_comment_lines = 2
# max_comment_chars = 240
# max_doc_lines = 5
# max_doc_chars = 600
# max_comment_ratio = 0.30
# min_lines_for_ratio = 20

# [[rules]]
# patterns = ["docs/**", "**/*.md", "examples/**", "vendor/**"]
# exempt = true

# Later rules win, so this puts a maintained fork back under the budget.
# [[rules]]
# patterns = ["vendor/our-fork/**"]
# exempt = false
```

When newly added commentary exceeds the configured budget, the guard reports advice back to the agent after the edit. See [Configuration](../../configuration.md#guard-policies) for scope precedence.

## Limits

- Feedback is advisory and does not revert or block edits.
- Shell writes and unsupported custom tools may not receive feedback.
- On Antigravity, the guard tracks native `write_file` and `edit_file` calls using before-and-after file snapshots and appends advice to the tool result. Shell writes through `run_command`, MCP tools, and other unsupported tools are outside native Antigravity coverage.
- On Grok Build, the guard registers `PostToolUse` in `.grok/hooks/harness.json` for the Terminal UI (requiring `/hooks-trust` at project scope) and `postToolUse` in `.cursor/hooks.json` for Agents Window, covering `Write`/`write`, `Edit`/`MultiEdit`/`StrReplace`/`search_replace`, and supported shell writes (`Bash`/`Shell`/`PowerShell`/`run_terminal_command`). When Agents Window omits diff strings on `StrReplace`, the hook falls back to inspecting the file on disk.
- Start your session in the project whose policy you want to use.
