# Extensions

Harness includes two distinct groups of extensions: **VS Code extensions** for managing visible agent sessions and Auto Run in your editor, and **Pi extensions** that customize Pi's terminal UI, shell jobs, and prompt behavior.

Install any package from the interactive catalogue or with `harness install <package>`. Restart VS Code after installing Aboard, or restart Pi (or run `/reload`) after installing a Pi extension.

## VS Code extensions

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`aboard`](extensions/aboard.md) | VS Code extension | Claude Code, ChatGPT, Pi | VS Code extension for visible interactive and background agent sessions plus Auto Run |
| [`auto`](extensions/auto.md) | Hook + Skill (Aboard companion) | Claude Code, ChatGPT, Pi | Routes `/auto` and `/auto --dry` from your agent to an active Aboard session (installed with `aboard`) |

## Pi extensions

Install Pi extensions with `--platform pi` (for example, `harness install calm --platform pi --scope user`).

| Package | Type | Platforms | Purpose |
| --- | --- | --- | --- |
| [`background-shell`](productivity/background-shell.md) | Pi extension | Pi | Background shell jobs in Pi with completion notifications, `/ps` output browsing, and cancellation |
| [`calm`](productivity/calm.md) | Pi extension (External fork, Kun Chen) | Pi | Keeps Pi transcripts quiet by showing each tool call in a compact transient block |
| [`clear-alias`](productivity/clear-alias.md) | Pi extension | Pi | Aliases Pi's `/new` command as `/clear` to start a fresh session |
| [`copy-all`](productivity/copy-all.md) | Pi extension | Pi | Copies the current Pi conversation's user and assistant messages to the clipboard |
| [`effort-alias`](productivity/effort-alias.md) | Pi extension | Pi | Aliases Pi's `/thinking` command as `/effort` to set session reasoning effort |
| [`environment-context`](productivity/environment-context.md) | Pi extension | Pi | Adds OS details, session-start timestamp, and a compact Git status snapshot to Pi context |
| [`file-mentions`](productivity/file-mentions.md) | Pi extension | Pi | Automatically includes `@referenced` text files and bounded folder listings in Pi prompts |
| [`polished-code-blocks`](productivity/polished-code-blocks.md) | Pi extension | Pi | Renders numbered Pi code blocks with rounded frames, syntax highlighting, and exact-content copying |
| [`statusline`](productivity/statusline.md) | Pi extension | Pi | Minimal Pi footer with project, branch, provider, model, thinking level, and context usage |
| [`tool-inspector`](productivity/tool-inspector.md) | Pi extension | Pi | Lists installed Pi tools at startup and inspects their contracts with `/tools` |
| [`turn-timer`](productivity/turn-timer.md) | Pi extension | Pi | Shows elapsed time since the latest user input beside Pi's Working label |
| [`web-toolkit-native`](productivity/web-toolkit.md) | Pi extension | Pi | Native Pi `web_search` and `web_fetch` tools backed by the Web Toolkit CLI |

Pi also has two guard-focused extensions (`exclude-unwanted-tools` and `slash-command-guard`), listed under [Guards](guards.md).
