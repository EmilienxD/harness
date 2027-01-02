# Mid-prompt skills

Platforms: **Claude Code, ChatGPT, Pi, Antigravity**.

Expand invocable skills even when you mention them after other text in your prompt, for example, `Review this change /decisions` in Claude Code or Antigravity, or `Review this change $decisions` in ChatGPT. Leading invocations remain handled by each provider's native skill loader.

## Install

```bash
harness install mid-prompt-skills
```

Add `--platform claude`, `--platform chatgpt`, `--platform pi`, or `--platform antigravity` as needed, and `--scope user` to install for your user profile. See [installation and scope](../../getting-started.md).

`mid-prompt-skills` uses native hooks on Claude Code, ChatGPT, and Antigravity, and an input extension on Pi. No extra CLI, MCP server, or second model call is required.

## How it works by provider

### Claude Code

Arguments run from the skill mention to the end of its line or the next skill mention. The hook ignores fenced code blocks, skills Claude already expanded, skills disabled in `skillOverrides`, and skills marked `user-invocable: false` or `context: fork`.

It searches managed, personal, and project skills plus `.claude/commands/`. Plugin skills and skills from `--add-dir` are outside its search. Because it expands after the prompt is submitted, it cannot reproduce shell injection inside skill content or frontmatter controls such as `allowed-tools` and `model`; put a skill at the start of your prompt when you need those features.

### ChatGPT/Codex

Recognizes bare `$skill-name` mentions and linked mentions created by the skill picker, ignoring fenced code blocks. Bare names search `.agents/skills` from the working directory through the repository root, `~/.agents/skills`, and local Codex skill roots. Linked mentions load the selected skill instructions directly, so plugin skills work when chosen through the picker.

ChatGPT skills receive the original prompt rather than Claude-style argument substitution.

### Pi

Uses a native input extension to expand later `/skill:name` mentions from Pi's resolved skills (including explicit-only and package skills). A leading invocation stays with Pi's native loader, and mentions inside fenced code blocks or inline code are skipped.

### Antigravity CLI

Start a new Antigravity session after installing and approve the hook when prompted.

When you write something like `Investigate this change, then /decisions`, consecutive leading commands stay with Antigravity's native loader. For later mentions, the adapter adds one user-level instruction step per distinct skill in mention order, including the skill's source directory for relative references. It does not replace your message, run skill scripts, grant tool permissions, or terminate a turn.

- **Discovery order:** Within a single mounted workspace, direct unversioned skill folders are searched in order: CLI-specific personal skills (`~/.gemini/antigravity-cli/skills/`, `~/.gemini/skills/`), the mounted project's `.agents/skills/` (when that project's hook is active), `~/.gemini/config/skills/`, and `~/.agents/skills/`. Manual-only skills can be invoked by name. Disabled skills and ambiguous collisions between the two CLI-specific personal roots are skipped.
- **Trust boundary:** A user-scope hook reads personal skills only and does not load repository skills just because a workspace is mounted. To load project skills, install and approve the project-scope hook. When both exist, the personal hook defers to the project copy.
- **Limits:** No plugin catalog, renamed skills, version channels, symlinks, multi-root resolution, or arbitrary paths. Custom personal manifest entries and inherited/project manifests can disable expansion for affected skills; use a leading native invocation instead.
- **State:** Tracks only a session hash and the last handled input index under `$HARNESS_STATE_DIR/mid-prompt-skills/` (default `~/.harness/mid-prompt-skills/`), so identical prompts at new turns expand normally while retries do not re-trigger.

See Google's documentation for [PreInvocation hooks](https://antigravity.google/docs/hooks/), [ACP hook working directory](https://antigravity.google/docs/ide/extensions/acp/), [agent skills](https://antigravity.google/docs/skills/), and [CLI discovery precedence](https://antigravity.google/docs/customization-discovery/?tab=cli).

### Grok Build (unsupported)

Grok Build prompt hooks (`UserPromptSubmit` and `beforeSubmitPrompt`) discard allowing stdout, so mid-prompt skill injection is not supported on Grok Build. Invoke skills at the start of a prompt with `/skill-name`.

## Practical tips

- If a mid-prompt mention stays plain text, confirm the skill is in one of the searched locations (or select it with ChatGPT's skill picker).
- Wrap example mentions like `/skill-name` or `$skill-name` in fenced code blocks when you do not want them expanded.
