# Grok Build references

Minimal mirrored official documentation for Grok Build (formerly Cursor), covering both the Agents Window (ADE) and Terminal UI / CLI (`grok`) surfaces from [docs.grok.com](https://docs.grok.com).

## Start here

- Agents Window (ADE): [agents-window](agents-window/agents-window.md), [skills](agents-window/skills.md), [hooks](agents-window/hooks.md), [third-party hooks](agents-window/third-party-hooks.md), [subagents](agents-window/subagents.md).
- Terminal UI / CLI (`grok`): [skills and plugins](tui/skills-plugins-marketplaces.md), [hooks](tui/hooks.md), [subagents](tui/subagents.md), [headless and scripting](tui/headless-scripting.md), [CLI reference](tui/cli-reference.md), [settings reference](tui/settings-reference.md).

## Maintenance

The source index below is consumed by `scripts/update_references.py`. Refresh from the repository root:

```bash
uv run python scripts/update_references.py docs/GROK-REFERENCES
```

Payloads are unmodified upstream Markdown text.

## Source index

- [agents-window/agents-window.md](./agents-window/agents-window.md)
  - Source: https://docs.grok.com/build/agents-window/agent/agents-window.md

- [agents-window/skills.md](./agents-window/skills.md)
  - Source: https://docs.grok.com/build/agents-window/skills.md

- [agents-window/hooks.md](./agents-window/hooks.md)
  - Source: https://docs.grok.com/build/agents-window/hooks.md

- [agents-window/third-party-hooks.md](./agents-window/third-party-hooks.md)
  - Source: https://docs.grok.com/build/agents-window/reference/third-party-hooks.md

- [agents-window/subagents.md](./agents-window/subagents.md)
  - Source: https://docs.grok.com/build/agents-window/subagents.md

- [tui/skills-plugins-marketplaces.md](./tui/skills-plugins-marketplaces.md)
  - Source: https://docs.grok.com/build/features/skills-plugins-marketplaces.md

- [tui/hooks.md](./tui/hooks.md)
  - Source: https://docs.grok.com/build/features/hooks.md

- [tui/subagents.md](./tui/subagents.md)
  - Source: https://docs.grok.com/build/features/subagents.md

- [tui/headless-scripting.md](./tui/headless-scripting.md)
  - Source: https://docs.grok.com/build/cli/headless-scripting.md

- [tui/cli-reference.md](./tui/cli-reference.md)
  - Source: https://docs.grok.com/build/cli/reference.md

- [tui/settings-reference.md](./tui/settings-reference.md)
  - Source: https://docs.grok.com/build/settings/reference.md
