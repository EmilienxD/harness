# Command Guard

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Stop known dangerous shell commands before they run.

## When to use it

Use it when agent work involves Git, package managers, or shell scripts and you want a check against common destructive mistakes.

## Install

```bash
harness install command-guard
```

Add `--platform pi` for Pi, `--platform antigravity` for Antigravity, or choose another provider with the options in [Get started](../../getting-started.md). Restart your agent (or start a new Antigravity session; in Pi run `/reload` and approve project resources when prompted).

## Use it

Restart your agent after installation. Review the installed starter policy and adjust its command patterns and reasons for your repository. A matching command is denied and the agent receives the reason. The starter covers destructive operations, force pushes, credential access, and network content piped into a shell.

Rules inspect command text. Commands hidden inside scripts or unsupported tools can escape this check.

## Limits

This is a guardrail for supported agent tool calls, not a security sandbox. Start the session in the project whose policies you want to use.

On Antigravity (`agy`), the hook intercepts native `run_command` (`CommandLine`) `PreToolUse` calls via `.agents/hooks.json` (project) or `~/.gemini/config/hooks.json` (user) and returns an explicit native `{"decision": "deny", "reason": "..."}` with exit code `0` for configured denials and evaluable policy/payload errors. Remaining Antigravity bypass limits still apply: user/workspace hooks fail open if the Python executable is missing or crashes before running, if the hook times out, if workspace trust restricts `.agents/hooks.json`, or if a command runs through an unsupported tool or hidden inside an embedded script.

See [Configuration](../../configuration.md#guard-policies) for scope and customization.
