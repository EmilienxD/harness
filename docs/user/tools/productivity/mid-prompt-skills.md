# Mid-prompt skills

Platforms: **Claude Code, ChatGPT, Pi, Antigravity CLI**.

Install with `harness install mid-prompt-skills`. See [installation and scope](../../getting-started.md).

## Use it

`mid-prompt-skills` uses Claude Code/ChatGPT hooks and a native Pi input extension. Once installed, it expands an invocable skill even when the mention appears after other text in your message.

For example, `Review this change /decisions` works in Claude Code and `Review this change $decisions` works in ChatGPT. A leading invocation remains handled by the provider's native skill loader.

## What happens

In Claude Code, arguments run from the skill mention to the end of its line or the next skill mention. The hook skips skills Claude already expanded, skills disabled in `skillOverrides`, and skills marked `user-invocable: false` or `context: fork`. It searches managed, personal, and project skills and `.claude/commands/`. Plugin skills and skills from `--add-dir` are outside its search.

It cannot reproduce shell injection in skill content or frontmatter controls such as `allowed-tools` and `model`. Place a skill at the beginning of the prompt when those features matter.

In ChatGPT, the hook recognizes a bare `$skill-name` and the linked mention created by the skill picker. Bare names search `.agents/skills` from the working directory through the repository root, the user's `~/.agents/skills`, and local Codex skill roots. A linked mention loads its selected agent instructions, so plugin skills work when selected through the picker.

ChatGPT skills receive the original prompt rather than Claude-style argument substitution. Both adapters ignore mentions inside fenced code blocks.

## Practical note

If a mid-message invocation stays plain text, confirm that the skill is stored in one of the searched locations or select it through ChatGPT's skill picker. Put examples containing `/skill-name` or `$skill-name` in fenced code blocks when you want them treated as examples rather than invocations.

## Antigravity CLI

Install with `harness install mid-prompt-skills --platform antigravity`. To install for your user, add `--scope user`. Start a new Antigravity session and use its ordinary hook approval flow. No Paseo extension, MCP server, extra CLI, or second model is required by the hook.

Use `Investigate this change, then /decisions`. The native loader keeps consecutive **leading** commands. For later names the adapter adds one user-level instruction step per distinct skill, in mention order, with the skill's source directory for relative references. It does not replace the message, run skill scripts, grant tool permissions, or terminate a turn.

- **Discovery:** One mounted workspace. For direct, unversioned folders whose names match their skill names, the selected order is CLI-specific personal skills (`~/.gemini/antigravity-cli/skills/`, `~/.gemini/skills/`), the mounted project's `.agents/skills/` when Antigravity actually dispatches that project's hook, `~/.gemini/config/skills/`, then `~/.agents/skills/`. Manual-only skills can be named explicitly. A slash-disabled winner is not loaded, including when a lower-priority copy exists. A collision between the two CLI-specific roots is skipped because their tie-break is not documented.
- **Trust:** A personal hook does not treat the list of mounted workspaces as proof of approval. It reads personal skills only, skipping names shadowed by a local directory. To load repository skills, install and approve the project hook. Neither registration walks into parent repositories or follows skill symlinks. When both registrations exist, the personal hook defers to the project copy.
- **Limits:** No plugin catalogue, renamed skills, version channels, symlinks, multi-root resolution or arbitrary paths. Personal manifest exclusions apply per skill, except for the two CLI-specific roots. Custom personal entries block personal fallback. Inherited manifests, project manifests and repository customization configurations prevent expansion. Use a native leading invocation instead. Put examples in fenced code blocks.
- **Turn identity:** On the first `PreInvocation`, the adapter requires the final record in the bounded transcript tail to be a matching `USER_INPUT` with a step index. For `USER_EXPLICIT` records the hook checks the first `USER_REQUEST` and ignores the accompanying metadata. Missing or unfamiliar records produce no injection. A small database under `$HARNESS_STATE_DIR/mid-prompt-skills/` (default: `~/.harness/mid-prompt-skills/`) stores only a session hash and last handled input index. Identical submissions at new indices work; retries and background callbacks do not reuse a completed input.
- **Verification boundary:** On Windows, installed project/user hook subprocesses were exercised with synthetic event sequences, racing retries, and disposable relative-file effects. Authenticated `agy` 1.6.6 ACP and Paseo 0.23.2 (separate local daemon, MCP disabled) ran project hooks with manual-only skills. Two ordered markers appeared on both identical submissions. A relative file read returned a fresh test value. A mixed leading/later turn injected one later skill on invocation zero and none after the tool call. Fenced examples did not advance the cursor.

Contracts: [PreInvocation hooks](https://antigravity.google/docs/hooks/), [ACP hook working directory](https://antigravity.google/docs/ide/extensions/acp/), [agent skills](https://antigravity.google/docs/skills/), [CLI discovery precedence](https://antigravity.google/docs/customization-discovery/?tab=cli).
