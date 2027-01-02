# AGENTS.md

## Project Shape

Harness is the canonical catalogue and installer for independently selectable agent skills, hooks,
command-line tools, and optional apps for Claude Code, ChatGPT, and Pi. Each tool guide records
its supported platforms, implementation decisions and acceptance limits. The deterministic real-CLI
E2E environment verifies native provider integrations. Harness also owns persistent visible-session
commands and ask/reply state.

`uvx --from <pinned source> harness` opens the interactive catalogue menu by default and also exposes the
non-interactive installer commands `install`, `uninstall`, `upgrade`, `list`, and `info`. Keep installer
operations distinct from the persistent runtime (channel, worker and legacy recovery) and the shipped persistent-session commands `run`, `ask`, `reply`, `resume`, and `watch`.

## Repository Layout

- `src/harness_cli/`: Ephemeral Python installer, catalogue, platform adapters, receipts, settings
  merging, and TUI.
- For Subagents packaging, migration or retirement, consult `docs/user/tools/productivity/subagents.md`. Test both the shipped pin and local wheel; preserve standalone callers and recovery for old receipts.
- `harness/productivity/subagents/`: Hook-free pairing skills and persistent Python runtime. Old provider hooks serve compatibility tests and older installations, not new discussions.
- `harness/<category>/<tool>/`: installable packages. User-facing usage, platform support,
  implementation decisions and verification limits live in `docs/user/tools/` by tool;
  the root `README.md` is the catalogue overview. Inspect a platform `SKILL.md` when implementation details are needed.
- `harness/vscode/`: Aboard's VS Code installer package and its coupled Auto Run integration.
- `harness/internal/`: non-selectable shared dependencies (such as Pi transport); tool-specific
  entry points and policy cores stay with their tools.
- `apps/aboard/`: application implementation, with its own user-facing `README.md` and local `AGENTS.md`
  navigation map.
- `apps/docs/`: documentation website; renders `docs/user/`. Follow its local `AGENTS.md` for app work.
- `tests/unit/`: installer, catalogue, platform, settings, receipt, and session tests.
- `tests/e2e/`: deterministic real-CLI E2E infrastructure shared with Aboard.
- `docs/CLAUDE-REFERENCES/`: mirrored official Claude Code documentation.
- `docs/CHATGPT-REFERENCES/`: mirrored official ChatGPT documentation.
- `docs/PI-REFERENCES/`: mirrored official Pi documentation, API declarations, and selected extension examples.
- `docs/ANTIGRAVITY-REFERENCES/`: mirrored official Antigravity documentation.
- `docs/GROK-REFERENCES/`: mirrored official Grok Build (Agents Window and Terminal UI) documentation.
- `docs/user/tools/`: per-tool guides across providers; keep support status and acceptance evidence with each tool.
- `docs/user/configuration.md`: shared installation roots, ownership, settings and dependency packaging.
- `scripts/update_references.py`: refreshes the mirrored upstream documentation.

## Skill design

- Prefer conversational continuation and optional references for steps of one workflow; reserve separate skills for distinct developer intentions.
- Make skills conversational. A developer should only need the skill name and its purpose.
  Use sensible defaults when invoked by name alone. Accept scope, focus, and preferences in
  natural language; ask only for missing information that changes the outcome.
- Keep judgment in a shared `SKILL.md`, specialized guidance in optional references, and
  deterministic work in scripts the agent can run explicitly. Put flags and strict syntax on
  those scripts rather than asking developers to memorize them.
- Use hooks or extensions when behavior depends on a lifecycle event, such as denying a command
  before execution. Prefer an explicit script over a hook that only preloads context or saves a
  model turn. Keep provider adapters thin and verify behavior through the actual provider.

## Catalogue Package Shape

Each installable tool lives below a category directory and has a `harness.toml` with `name`, `version`,
`description`, and at least one
`[[files]]` or `[[actions]]` entry. Bump `version` whenever its payload, fragment, dependency, or action
changes; a tool without a manifest is invisible to the installer.
Packages below `harness/archived/`, `harness/deprecated/`, and `harness/in-progress/` are excluded from catalogue discovery. `in-progress/` holds unfinished tools until they are ready to install.

Shared payloads live at the package root; shallow product folders are overlays:

```text
harness/<category>/<tool>/
├── harness.toml
├── SKILL.md          # one shared skill, with support files beside it
├── <skill>/         # each shared skill when a package contains several
├── <tool_name>_hook.py  # shared Python policy/core and current hook entry points
├── <support>.py     # modules the hook imports, installed beside it
├── claude/           # shallow Claude-only files and settings.fragment.json
├── chatgpt/          # shallow ChatGPT-only files and hooks.fragment.json
└── pi/               # Pi-only extension entry points, when implemented
```

Omit empty overlays. Keep manifests and product-neutral documentation at the tool root. Each skill
stores its ChatGPT metadata in `chatgpt/openai.yaml`, with `chatgpt/` beside its associated `SKILL.md`.
For multi-skill packages, this is `<skill>/chatgpt/openai.yaml`. Manifests map shared skill files and
metadata explicitly to installed `skills/` destinations, keeping source overlays out of installed
skill directories. Claude/ChatGPT hook payloads map to `hooks`; Pi helpers map to `support`.
Preserve real internal project trees such as `runtime/src/`; never mirror installation roots inside overlays or restore a `targets/` override directory.

## Pi Provider Work

For tool work, read its guide under `docs/user/tools/` for shipped behavior, implementation
decisions and acceptance limits. For installer or shared packaging changes, read
`docs/user/configuration.md`. Use `docs/PI-REFERENCES/README.md` to reach official Pi API evidence.
Keep provider-specific details in the relevant tool guide and shared installation rules in
the configuration guide.

- Keep proposed support distinct from shipped support in documentation and catalogue declarations.
  Add Pi mappings and bump package versions when the corresponding payload/support ships.
- Reuse shared skills and Python cores. Put native Pi translation in shallow `pi/` overlays and
  map executable entry points to `extensions` and Python/TypeScript helpers to `support`
  inside complete npm packages installed and removed through Pi. Bundle selected helper dependencies
  under each package's `harness/`; keep editable project policies in `.harness/guards/` and user
  policy starters in `<PI_CODING_AGENT_DIR>/harness/`.
- Handle providers explicitly; replace binary Claude/ChatGPT fallbacks when extending a boundary.
- Reconstruct Pi state from active session ancestry and observed tool outcomes, including nested
  calls. Required guard loading and tool coverage need evidence before a restricted launch.
- Verify deterministic commands through effects and inference-request counts, and guards through
  denied mutations.

## Code and Documentation Rules

- **No em dashes (U+2014):** Keep em dashes out of the repository (source, tests, skills, manifests, and documentation, excluding mirrored upstream references under `docs/*-REFERENCES/` and Next.js-generated rule blocks). Use commas, periods, colons, or parentheses instead, and use `\u2014` escapes when code or tests must match the character at runtime. `apps/docs` `npm run check` and `tests/unit/test_public_docs.py` enforce public documentation (`README.md`, `docs/user/**/*.md`, `apps/aboard/README.md`, `apps/grill/README.md`, and `apps/docs/src/content/site.ts`).
- **No explanatory comments, section banners, or docstrings:** Let names and structure carry meaning; omit explanatory comments, section-divider banners, and docstrings across source, tests, scripts, SQL, and configuration files. Keep only functional directives that tools or runtimes consume: shebangs (such as `#!/usr/bin/env python3`), linter/type-checker pragmas (`# noqa`, `# type: ignore`, `# pragma`, `eslint-disable`, `@ts-nocheck`), tool-managed markers (`<!-- BEGIN:nextjs-agent-rules -->`), and commented-out option templates in starter `.toml` files.
- **Canonical provider names:** Tool guides under `docs/user/` must list supported providers using only canonical names (`Claude Code`, `ChatGPT`, `Pi`, `Antigravity`) on their `Platforms:` line so every provider logo resolves cleanly.
- **External tools:** Third-party tools included in the catalogue for convenience must be clearly marked as external with their creator and upstream source link.

## Commands

From the repository root:

```powershell
uv sync
uv run harness
uv run harness --help
uv run pytest
uv run python scripts/update_references.py docs/CLAUDE-REFERENCES docs/CHATGPT-REFERENCES docs/PI-REFERENCES docs/ANTIGRAVITY-REFERENCES docs/GROK-REFERENCES
```

For Aboard commands, work from `apps/aboard/` and follow its local `AGENTS.md`.

## Tests

- After docs or navigation changes, run `npm run check` from `apps/docs/`. Add new tool guides
  to `apps/docs/src/content/site.ts` unless their folder is covered by a `{ dir }` navigation group.

- Generate authentication values inside isolated test fixtures. Production env files and private
  user/project configuration are not test inputs; never copy their values into source or fixtures.
- Run `uv run pytest` after catalogue or installer changes; the suite covers reconciliation and
  receipt-driven removal.
- Use the `harness-e2e` skill for work under `tests/e2e/` or `apps/aboard/test/e2e/`.
- For Pi tool acceptance, use the real JSON/RPC fixture in `tests/e2e/README.md`; assert effects,
  session outcomes, and request counts. Mocked hook tests alone do not establish Pi support.
- Consult the mirrored official references for product behavior instead of relying on memory.
- Never assert exact or partial equality against agent prompt strings, because prompt text is not a meaningful contract and checks like the presence of "review" are useless.

## References

- Use the `writing-for-agents` skill when writing or updating skills, agent rules, or agent-facing references.
- For provider skills, hooks/extensions, configuration, sessions, or permissions, consult `docs/CHATGPT-REFERENCES/`, `docs/CLAUDE-REFERENCES/`, `docs/PI-REFERENCES/`, `docs/ANTIGRAVITY-REFERENCES/`, or `docs/GROK-REFERENCES/` before relying on memory. Complete your search with web searches if you cannot find what you need there.
