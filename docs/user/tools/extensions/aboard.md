# Aboard

Platforms: **Claude Code, ChatGPT, Pi**.

VS Code extension for managing interactive coding agent sessions, background delegations, and issue-driven Auto Run queues.

## When to use it

Use Aboard when you want to:

- Launch Claude Code, ChatGPT, or Pi sessions in visible VS Code terminals and arranged pane layouts
- Track live work in **Agent Fleet** and revisit or reopen past conversations in **Recent Activity**
- Watch background delegations without leaving your editor
- Process a queue of labeled GitHub issues with Auto Run

## Install

```bash
harness install aboard
```

See [Get started](../../getting-started.md) for provider and scope options. Installing Aboard also installs the [`auto`](auto.md) command bridge and the issue-reader skills it needs. Reload VS Code after installation.

## Start a session

Open your project in VS Code and initialize it in the Aboard panel.

- Use **Run Agent**, **Run Claude Code**, **Run Codex**, or **Run Pi** to start a single interactive terminal session.
- Use **Launch layout** to open a multi-pane preset grid.
- Inspect active work in **Agent Fleet** and completed work in **Recent Activity**.
- Select a background agent or run **Aboard: Watch Background Agent** from the Command Palette to follow its progress.

## Use Auto Run

Auto Run works through labeled GitHub issues using visible worker terminals and recoverable queue state.

1. Review the issue forecast in the Aboard panel, or run `/auto --dry` (Claude Code, Pi) or `$auto --dry` (ChatGPT) inside an Aboard-launched session.
2. Start the queue from the panel or with `/auto` / `$auto`.
3. Choose the mode that fits the task:
   - **AFK mode** accepts a successful worker result with one clean commit.
   - **HITL mode** waits for you to accept the work by creating one nonempty commit with a clean working tree.
4. Review the final pull request before merging unless you have explicitly enabled automatic merging.

Interrupted runs keep recovery state so you can stop and resume safely. For full workflow diagrams and configuration details, see the [Aboard README](https://github.com/EmilienxD/harness/blob/main/apps/aboard/README.md).

## Practical limits

- Install and authenticate each provider CLI you plan to launch.
- Use [Configuration](../../configuration.md#agent-launches) for provider and launch defaults.
- Working directories, Git worktrees, and tool restrictions do not provide operating-system isolation.
