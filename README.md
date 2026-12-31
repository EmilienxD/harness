![Harness Banner](assets/harness_banner.png)

# Harness

Harness is a catalogue and installer for small, independently selectable skills, hooks, CLI tools, guards, Pi extensions, and the optional Aboard VS Code extension for **Claude Code**, **ChatGPT**, **Pi**, and **Antigravity**.

Pick only the tools you want. Most skills run only when you invoke them, hooks act at narrow lifecycle boundaries with editable TOML policies, and you can install per project or across all your projects.

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run the interactive catalogue from your project directory:

```bash
uvx --from "git+https://github.com/EmilienxD/harness" harness
```

Choose your agents, scope (project or user), and tools, then review the plan before applying it. Restart your agent afterward (or run `/reload` in Pi). User-edited starter files are preserved on upgrades, and rerunning the catalogue lets you add, update, or remove tools at any time.

For scripts and automation, use the non-interactive commands:

```bash
# Install packages for Claude Code and ChatGPT (default platforms)
uvx --from "git+https://github.com/EmilienxD/harness" harness install audit issue-writers

# Target Pi or Antigravity explicitly, or preview with --dry-run
uvx --from "git+https://github.com/EmilienxD/harness" harness install command-guard --platform antigravity --dry-run

# Inspect, upgrade, or remove selections
uvx --from "git+https://github.com/EmilienxD/harness" harness list
uvx --from "git+https://github.com/EmilienxD/harness" harness info subagents
uvx --from "git+https://github.com/EmilienxD/harness" harness upgrade
uvx --from "git+https://github.com/EmilienxD/harness" harness uninstall audit
```

Invoke skills as `/skill-name` in Claude Code and Antigravity, `$skill-name` in ChatGPT, or `/skill:skill-name` in Pi. Use `--scope user` to install across all projects, `--root <path>` to target another directory, or `--json` for machine-readable output. See [Get started](docs/user/getting-started.md) and [Configuration](docs/user/configuration.md) for scopes, shared roots, and options.

## Tools

All 54 selectable tools in the active catalogue are listed below. Click a tool name for its full guide (platforms, configuration, and usage). Tools marked **External** are created by third-party authors and included in the catalogue for convenience.

| Tool | Type | What it's used for | GitHub |
| --- | --- | --- | --- |
| [**aboard**](docs/user/tools/extensions/aboard.md) | VS Code extension | Manage visible interactive and background agent sessions plus issue-driven Auto Run in VS Code (includes `/auto`). | [harness/vscode/aboard](https://github.com/EmilienxD/harness/tree/main/harness/vscode/aboard) |
| [**agent-launcher**](docs/user/tools/productivity/agent-launcher.md) | CLI + Skill | Project-configurable launcher (`cch`, `cxh`, `agh`) for Claude Code, Codex, and Antigravity. | [harness/productivity/agent-launcher](https://github.com/EmilienxD/harness/tree/main/harness/productivity/agent-launcher) |
| [**audit**](docs/user/tools/workflows/audit.md) | Skill | Conversational read-only codebase audit that saves evidence-backed findings as Git-ignored Markdown. | [harness/planning/audit](https://github.com/EmilienxD/harness/tree/main/harness/planning/audit) |
| [**background-shell**](docs/user/tools/productivity/background-shell.md) | Pi extension | Run background shell jobs in Pi with automatic completion notifications, output browsing, and cancellation. | [harness/productivity/background-shell](https://github.com/EmilienxD/harness/tree/main/harness/productivity/background-shell) |
| [**breakdown-help-wanted-issue**](docs/user/tools/workflows/breakdown-help-wanted-issue.md) | Skill | Explore a feature request or `[AI]-help-wanted` issue against the codebase and agree on what to build. | [harness/planning/breakdown-help-wanted-issue](https://github.com/EmilienxD/harness/tree/main/harness/planning/breakdown-help-wanted-issue) |
| [**calm**](docs/user/tools/productivity/calm.md) | Pi extension (External fork, Kun Chen) | Keep Pi output quiet while showing each tool call in its own transient chat block. | [harness/productivity/calm](https://github.com/EmilienxD/harness/tree/main/harness/productivity/calm) |
| [**caveman**](docs/user/tools/productivity/caveman.md) | Skill | Ultra-compressed communication mode that cuts response token usage by ~75%. | [harness/productivity/caveman](https://github.com/EmilienxD/harness/tree/main/harness/productivity/caveman) |
| [**chrome-devtools**](docs/user/tools/productivity/chrome-devtools.md) | CLI + Skill (External, Google) | Upstream Chrome DevTools CLI and skill for browser interaction, screenshots, network inspection, and debugging. | [harness/productivity/chrome-devtools](https://github.com/EmilienxD/harness/tree/main/harness/productivity/chrome-devtools) |
| [**cleanup-git**](docs/user/tools/productivity/cleanup-git.md) | Skill + script | Inspect every local branch and worktree in a read-only inventory before confirming cleanup. | [harness/productivity/cleanup-git](https://github.com/EmilienxD/harness/tree/main/harness/productivity/cleanup-git) |
| [**clear-alias**](docs/user/tools/productivity/clear-alias.md) | Pi extension | Alias Pi's `/new` command as `/clear` to start a fresh session. | [harness/productivity/clear-alias](https://github.com/EmilienxD/harness/tree/main/harness/productivity/clear-alias) |
| [**command-guard**](docs/user/tools/guards/command-guard.md) | Hook (hooks + Pi extension) | Pre-tool guard that blocks dangerous Bash and PowerShell commands using an editable TOML policy. | [harness/guards/command-guard](https://github.com/EmilienxD/harness/tree/main/harness/guards/command-guard) |
| [**copy-all**](docs/user/tools/productivity/copy-all.md) | Pi extension | Copy the current Pi conversation's user and assistant messages to the clipboard. | [harness/productivity/copy-all](https://github.com/EmilienxD/harness/tree/main/harness/productivity/copy-all) |
| [**decisions**](docs/user/tools/productivity/decisions.md) | Skill | Review choices made in the current conversation and highlight important low-confidence decisions. | [harness/productivity/decisions](https://github.com/EmilienxD/harness/tree/main/harness/productivity/decisions) |
| [**effort-alias**](docs/user/tools/productivity/effort-alias.md) | Pi extension | Alias Pi's `/thinking` command as `/effort` to set session reasoning effort. | [harness/productivity/effort-alias](https://github.com/EmilienxD/harness/tree/main/harness/productivity/effort-alias) |
| [**enable-desktop-notification**](docs/user/tools/productivity/enable-desktop-notification.md) | Hook + Skill | Toggle desktop notifications for completed turns in the current session without a model call. | [harness/productivity/enable-desktop-notification](https://github.com/EmilienxD/harness/tree/main/harness/productivity/enable-desktop-notification) |
| [**environment-context**](docs/user/tools/productivity/environment-context.md) | Pi extension | Inject OS info, session-start timestamp, and a compact Git status snapshot into Pi context. | [harness/productivity/environment-context](https://github.com/EmilienxD/harness/tree/main/harness/productivity/environment-context) |
| [**exclude-unwanted-tools**](docs/user/tools/guards/exclude-unwanted-tools.md) | Pi extension | Remove `powershell`, `codemode`, `find`, `grep`, and `ls` from Pi's tool registry. | [harness/guards/exclude-unwanted-tools](https://github.com/EmilienxD/harness/tree/main/harness/guards/exclude-unwanted-tools) |
| [**file-mentions**](docs/user/tools/productivity/file-mentions.md) | Pi extension | Automatically attach `@file` contents and bounded `@directory` listings to Pi prompts. | [harness/productivity/file-mentions](https://github.com/EmilienxD/harness/tree/main/harness/productivity/file-mentions) |
| [**flush-out-useless-tests**](docs/user/tools/workflows/flush-out-useless-tests.md) | Skill | Audit passing tests in up to 35 files for weak or duplicate checks and propose cleanup for approval. | [harness/building/flush-out-useless-tests](https://github.com/EmilienxD/harness/tree/main/harness/building/flush-out-useless-tests) |
| [**grill-me**](docs/user/tools/workflows/grill-me.md) | Skill | Interview you directly in chat to stress-test a plan or design. | [harness/planning/grill-me](https://github.com/EmilienxD/harness/tree/main/harness/planning/grill-me) |
| [**grill-me-in-cloud**](docs/user/tools/workflows/grill-me-in-cloud.md) | Skill + CLI | Publish branching visual design interviews and editable Excalidraw diagrams to your private hosted board. | [harness/planning/grill-me-in-cloud](https://github.com/EmilienxD/harness/tree/main/harness/planning/grill-me-in-cloud) |
| [**handoff**](docs/user/tools/productivity/handoff.md) | Skill | Compact the current conversation into a handoff document for another agent. | [harness/productivity/handoff](https://github.com/EmilienxD/harness/tree/main/harness/productivity/handoff) |
| [**handoff-grilling**](docs/user/tools/productivity/handoff-grilling.md) | Skill | Preserve a `grill-me` conversation in a detailed handoff document. | [harness/productivity/handoff-grilling](https://github.com/EmilienxD/harness/tree/main/harness/productivity/handoff-grilling) |
| [**issue-readers**](docs/user/tools/workflows/issue-readers.md) | Skill set (2 skills + CLI) | Standalone `address-this` and `review-this` skills that fetch full GitHub issue graphs and pin commit context. | [harness/building/issue-readers](https://github.com/EmilienxD/harness/tree/main/harness/building/issue-readers) |
| [**issue-writers**](docs/user/tools/workflows/issue-writers.md) | Skill set (2 skills + CLI) | `to-spec` and `draft-issues` skills for drafting portable Markdown issue batches and publishing to GitHub safely. | [harness/building/issue-writers](https://github.com/EmilienxD/harness/tree/main/harness/building/issue-writers) |
| [**lavish**](docs/user/tools/workflows/lavish.md) | Skill (External, Kun Chen) | Create reviewable HTML artifacts with the Lavish Editor. | [harness/planning/lavish](https://github.com/EmilienxD/harness/tree/main/harness/planning/lavish) |
| [**mid-prompt-skills**](docs/user/tools/productivity/mid-prompt-skills.md) | Hook (hooks + Pi extension) | Expand skills mentioned after other prompt text when the agent leaves them as plain text. | [harness/productivity/mid-prompt-skills](https://github.com/EmilienxD/harness/tree/main/harness/productivity/mid-prompt-skills) |
| [**next-decision**](docs/user/tools/productivity/next-decision.md) | Skill | Walk through a plan's unresolved decisions one at a time with four options and a recommendation. | [harness/productivity/next-decision](https://github.com/EmilienxD/harness/tree/main/harness/productivity/next-decision) |
| [**no-new-documents**](docs/user/tools/guards/no-new-documents.md) | Hook + Skill (2 skills) | Route new files in configured documentation folders through user-approved drafts before placement. | [harness/guards/no-new-documents](https://github.com/EmilienxD/harness/tree/main/harness/guards/no-new-documents) |
| [**polished-code-blocks**](docs/user/tools/productivity/polished-code-blocks.md) | Pi extension | Render numbered Pi code blocks with rounded frames, syntax highlighting, and exact-content copying. | [harness/productivity/polished-code-blocks](https://github.com/EmilienxD/harness/tree/main/harness/productivity/polished-code-blocks) |
| [**prefer-fewer-comments**](docs/user/tools/guards/prefer-fewer-comments.md) | Hook (hooks + Pi extension) | Enforce advisory comment and docstring budgets on newly written code commentary. | [harness/guards/prefer-fewer-comments](https://github.com/EmilienxD/harness/tree/main/harness/guards/prefer-fewer-comments) |
| [**prototype**](docs/user/tools/workflows/prototype.md) | Skill | Build a throwaway logic or UI prototype on a dedicated branch to answer one design question. | [harness/planning/prototype](https://github.com/EmilienxD/harness/tree/main/harness/planning/prototype) |
| [**read-all-adrs**](docs/user/tools/workflows/read-all-adrs.md) | Skill | Read every Markdown ADR under `docs/adr/` for full architectural context. | [harness/planning/read-all-adrs](https://github.com/EmilienxD/harness/tree/main/harness/planning/read-all-adrs) |
| [**redirect-subagents**](docs/user/tools/guards/redirect-subagents.md) | Hook | Redirect Claude Code's built-in Agent tool subagents to alternate providers. | [harness/guards/redirect-subagents](https://github.com/EmilienxD/harness/tree/main/harness/guards/redirect-subagents) |
| [**resolving-merge-conflicts**](docs/user/tools/workflows/resolving-merge-conflicts.md) | Skill | Resolve in-progress Git merge and rebase conflicts while preserving intent on both sides. | [harness/engineering/resolving-merge-conflicts](https://github.com/EmilienxD/harness/tree/main/harness/engineering/resolving-merge-conflicts) |
| [**setup-command-aliases**](docs/user/tools/productivity/setup-command-aliases.md) | Skill | Add or update shell command aliases in PowerShell, Bash, or Zsh. | [harness/productivity/setup-command-aliases](https://github.com/EmilienxD/harness/tree/main/harness/productivity/setup-command-aliases) |
| [**setup-git-worktree-maker**](docs/user/tools/workflows/setup-git-worktree-maker.md) | Skill | Create a project-native command for generating fully initialized Git worktrees. | [harness/engineering/setup-git-worktree-maker](https://github.com/EmilienxD/harness/tree/main/harness/engineering/setup-git-worktree-maker) |
| [**setup-help**](docs/user/tools/workflows/setup-help.md) | Skill | Guide users through installation or configuration one verified step at a time. | [harness/shipping/setup-help](https://github.com/EmilienxD/harness/tree/main/harness/shipping/setup-help) |
| [**setup-text-replacements**](docs/user/tools/productivity/setup-text-replacements.md) | Skill | Add or update system-wide AutoHotkey text replacements (Windows only). | [harness/productivity/setup-text-replacements](https://github.com/EmilienxD/harness/tree/main/harness/productivity/setup-text-replacements) |
| [**slash-command-guard**](docs/user/tools/guards/slash-command-guard.md) | Pi extension | Reject unknown leading slash commands in Pi before sending them to the model. | [harness/guards/slash-command-guard](https://github.com/EmilienxD/harness/tree/main/harness/guards/slash-command-guard) |
| [**statusline**](docs/user/tools/productivity/statusline.md) | Pi extension | Minimal Pi footer showing project, branch, provider, model, thinking level, and context usage. | [harness/productivity/statusline](https://github.com/EmilienxD/harness/tree/main/harness/productivity/statusline) |
| [**stop-overthinking**](docs/user/tools/productivity/stop-overthinking.md) | Skill | Cut a stalled discussion down to a practical go/no-go decision and concrete next steps. | [harness/productivity/stop-overthinking](https://github.com/EmilienxD/harness/tree/main/harness/productivity/stop-overthinking) |
| [**subagents**](docs/user/tools/productivity/subagents.md) | Package (3 skills + CLI) | Pair independent local agent conversations and supervise explicit cross-provider background workers. | [harness/productivity/subagents](https://github.com/EmilienxD/harness/tree/main/harness/productivity/subagents) |
| [**tdd**](docs/user/tools/workflows/tdd.md) | Skill | Behavior-focused test-driven development in red-green vertical slices. | [harness/building/tdd](https://github.com/EmilienxD/harness/tree/main/harness/building/tdd) |
| [**todo-hitl**](docs/user/tools/productivity/todo-hitl.md) | Skill set (2 skills) | Mark deferred code work with `TODO(HITL)` for human review and address it deliberately. | [harness/productivity/todo-hitl](https://github.com/EmilienxD/harness/tree/main/harness/productivity/todo-hitl) |
| [**tool-inspector**](docs/user/tools/productivity/tool-inspector.md) | Pi extension | List Pi's installed tools at startup and inspect their contracts with `/tools`. | [harness/productivity/tool-inspector](https://github.com/EmilienxD/harness/tree/main/harness/productivity/tool-inspector) |
| [**turn-timer**](docs/user/tools/productivity/turn-timer.md) | Pi extension | Display elapsed time since the latest user input beside Pi's Working label. | [harness/productivity/turn-timer](https://github.com/EmilienxD/harness/tree/main/harness/productivity/turn-timer) |
| [**usage-limit-wait**](docs/user/tools/guards/usage-limit-wait.md) | Hook | Pause when a Claude or ChatGPT subscription usage window is exhausted and resume after reset. | [harness/guards/usage-limit-wait](https://github.com/EmilienxD/harness/tree/main/harness/guards/usage-limit-wait) |
| [**web-toolkit**](docs/user/tools/productivity/web-toolkit.md) | CLI + Skill | Skill for keyless local web search and page fetching through the Web Toolkit CLI. | [harness/productivity/web-toolkit](https://github.com/EmilienxD/harness/tree/main/harness/productivity/web-toolkit) |
| [**web-toolkit-native**](docs/user/tools/productivity/web-toolkit.md) | Pi extension | Native Pi `web_search` and `web_fetch` tools backed by the Web Toolkit CLI. | [harness/productivity/web-toolkit-native](https://github.com/EmilienxD/harness/tree/main/harness/productivity/web-toolkit-native) |
| [**websearch**](docs/user/tools/workflows/websearch.md) | Skill | Research a question using web and documentation sources and maintain a cited Markdown source index. | [harness/planning/websearch](https://github.com/EmilienxD/harness/tree/main/harness/planning/websearch) |
| [**writing-adrs**](docs/user/tools/workflows/writing-adrs.md) | Skill | Write and update architectural decision records as durable, refactor-resistant contracts. | [harness/planning/writing-adrs](https://github.com/EmilienxD/harness/tree/main/harness/planning/writing-adrs) |
| [**writing-for-agents**](docs/user/tools/productivity/writing-for-agents.md) | Skill | Guidance for writing predictable skills and instruction files consumed by agents. | [harness/productivity/writing-for-agents](https://github.com/EmilienxD/harness/tree/main/harness/productivity/writing-for-agents) |
| [**zoom-out**](docs/user/tools/productivity/zoom-out.md) | Skill | Produce a higher-level map of a codebase area. | [harness/productivity/zoom-out](https://github.com/EmilienxD/harness/tree/main/harness/productivity/zoom-out) |

## Documentation and apps

- [User documentation](docs/user/index.md): guides organized by [workflows](docs/user/tools/workflows.md), [productivity](docs/user/tools/productivity.md), [guards](docs/user/tools/guards.md), and [extensions](docs/user/tools/extensions.md).
- [Aboard](apps/aboard/README.md): optional VS Code extension for visible agent sessions and Auto Run (also installs the coupled [`auto`](docs/user/tools/extensions/auto.md) command skill).
- [Grill Me in Cloud](apps/grill/README.md): self-hosted web board used by `grill-me-in-cloud`.

## Development

For local work on the installer and catalogue:

```bash
uv sync
uv run pytest
uv run harness --help
```

To test an unpushed checkout against another repository, pass `--local <checkout-path>` before the subcommand:

```bash
uvx --no-cache --from . harness --local . install audit subagents --root /path/to/project
```

End-to-end tests live under `tests/e2e/` (`npm install`, `npm run check`, `npm test`).
