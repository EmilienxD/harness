# Command Guard

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

Stop known dangerous Bash and PowerShell commands before they run.

## When to use it

Use Command Guard when agent work involves Git, package managers, GitHub CLI, credentials, or shell scripts and you want a check against common destructive mistakes.

This is a guardrail for supported agent tool calls, not a security sandbox.

## Install

```bash
harness install command-guard
```

Add `--platform pi` for Pi, `--platform antigravity` for Antigravity, `--platform grok` (alias `cursor`) for Grok Build, or select another provider with the options in [Get started](../../getting-started.md). Restart your agent after installation (in Pi, run `/reload` and approve project resources when prompted; in the Grok Build Terminal UI, run `/hooks-trust` to approve project hooks).

## Configure the policy

Review the starter policy installed at `.harness/guards/command-guard.toml` (project scope, shared across providers) or `~/.harness/guards/command-guard.toml` (user scope; Pi user scope keeps its editable starter in its support directory).

The starter covers:

- Destructive file deletion on Unix and Windows (root, home directory, or whole Users tree)
- Raw-disk writes, formatting, and erasure
- `sudo rm` and shell fork bombs
- Network content piped directly into a shell or PowerShell evaluation (`iex`)
- Force pushes, remote branch/tag deletion, and destructive reflog/GC pruning
- Irreversible GitHub CLI operations and `gh auth token`
- System-wide permission, ownership, or ACL changes
- Password managers, keychains, and secret vaults

Rules use case-insensitive regular expressions (`[:space:]` is supported). When a command matches, it is denied and the agent receives the rule's `reason`:

```toml
version = 1

[[rules]]
reason = "forced remote Git history rewrite"
patterns = [
  "(^|[;&|[:space:]])git[[:space:]]+push[^;&|]*[[:space:]](-f([[:space:]]|$)|--force([=[:space:]]|$))",
]
```

If the policy file is missing or malformed, Command Guard denies commands until the policy is repaired. See [Configuration](../../configuration.md#guard-policies) for scope precedence and customization.

## Limits

- Rules inspect command text only. Commands hidden inside scripts or run through unsupported tools can bypass this check.
- Start your session in the project whose policy you want to use.
- On Antigravity, Command Guard intercepts native `run_command` calls via `.agents/hooks.json` (project) or `~/.gemini/config/hooks.json` (user) and returns explicit denials for policy matches and evaluable policy errors. Antigravity hooks still fail open if Python is missing or crashes before running, if the hook times out, or if workspace trust restricts `.agents/hooks.json`.
- On Grok Build, Command Guard registers `PreToolUse` in `.grok/hooks/harness.json` (`Bash`, `Shell`, `PowerShell`, and `run_terminal_command`) for the Terminal UI and `preToolUse` in `.cursor/hooks.json` (`Shell`, `Bash`, and `PowerShell`) for Agents Window, both with `failClosed: true`. Run `/hooks-trust` in the Terminal UI to activate project hooks.
