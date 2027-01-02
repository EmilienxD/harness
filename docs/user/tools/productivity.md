# Productivity tools

Install any package from the Harness catalogue, or run `harness install <package>` from your project directory. Invoke skills as `/skill-name` in Claude Code, Antigravity, or Grok Build, `$skill-name` in ChatGPT, or `/skill:skill-name` in Pi.

Looking for Pi UI or terminal extensions? See [Extensions](extensions.md).

## Skills

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`caveman`](productivity/caveman.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Ultra-compressed communication mode (~75% fewer tokens) |
| [`cleanup-git`](productivity/cleanup-git.md) | Skill + script | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Explains every local branch and worktree before confirming cleanup |
| [`decisions`](productivity/decisions.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Surfaces important decisions from the current work where confidence remains low |
| [`handoff`](productivity/handoff.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Compacts the conversation into a handoff doc for another agent |
| [`handoff-grilling`](productivity/handoff-grilling.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Preserves a grill-me conversation in a detailed handoff doc |
| [`next-decision`](productivity/next-decision.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Resolves a plan's open decisions one at a time with focused choices and a recommendation |
| [`setup-command-aliases`](productivity/setup-command-aliases.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Adds or modifies cross-platform shell command aliases (PowerShell, Bash, Zsh) |
| [`setup-text-replacements`](productivity/setup-text-replacements.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Adds or changes always-on AutoHotkey text replacements (Windows only) |
| [`stop-overthinking`](productivity/stop-overthinking.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Stops overthinking and gives a short, practical decision |
| [`todo-hitl`](productivity/todo-hitl.md) | Skill set (2 skills) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Marks deferred code work for human review and addresses it deliberately |
| [`writing-for-agents`](productivity/writing-for-agents.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Guidance for writing predictable documents consumed by agents |
| [`zoom-out`](productivity/zoom-out.md) | Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Gives a higher-level map of a codebase area |

## CLI tools, hooks, and multi-agent packages

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`agent-launcher`](productivity/agent-launcher.md) | CLI + Skill | Claude Code, ChatGPT, Antigravity | Project-configurable launcher (`cch`, `cxh`, `agh`) for Claude Code, Codex, and Antigravity |
| [`chrome-devtools`](productivity/chrome-devtools.md) | CLI + Skill (External, Google) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Upstream Chrome DevTools browser automation CLI and skill |
| [`enable-desktop-notification`](productivity/enable-desktop-notification.md) | Hook + Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Enables desktop notifications for final responses in the current session without a model call |
| [`mid-prompt-skills`](productivity/mid-prompt-skills.md) | Hook | Claude Code, ChatGPT, Pi, Antigravity | Loads explicitly named skills after other prompt text |
| [`subagents`](productivity/subagents.md) | Package (3 skills + CLI) | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Pairs local agent conversations and supervises explicit cross-provider background workers |
| [`web-toolkit`](productivity/web-toolkit.md) | CLI + Skill | Claude Code, ChatGPT, Pi, Antigravity, Grok Build | Keyless local web search and page fetching through the Web Toolkit CLI (Pi native tools in `web-toolkit-native`) |

Open a tool guide for invocation, configuration, platform differences, and practical limits. Install with `--platform pi`, `--platform antigravity`, or `--platform grok` (alias `cursor`) to select Pi, Antigravity, or Grok Build; omitted platforms default to Claude Code and ChatGPT. See [Configuration](../configuration.md) for shared installation roots and ownership.
