# Auto

Platforms: **Claude Code, ChatGPT, Pi**.

Routes `/auto` and `/auto --dry` (or `$auto` and `$auto --dry` in ChatGPT) from an active Aboard-launched session to Aboard's Auto Run queue.

Installed automatically with [Aboard](aboard.md). It is not independently selectable.

## When to use it

- Preview the planned queue of labeled GitHub issues with `/auto --dry` (Claude Code, Pi) or `$auto --dry` (ChatGPT).
- Start the queue with `/auto` or `$auto` after reviewing the forecast.

The Aboard panel offers the same forecast and start actions.

## How it works

The hook intercepts the command and sends it to the active Aboard session over its local authenticated bridge. Invoking `/auto` or `$auto` outside an Aboard-launched session is denied with guidance to launch from the Aboard panel.

If the command falls through to the skill text without being intercepted, the skill reports an error instead of starting a run.

## Configure the run

`auto` has no TOML policy file. Configure defaults in:

- `.harness/config.json`: set `autoRun.provider` and per-provider worker profiles under `providers.<provider>.autoRun.explore`, `.address`, and `.review`.
- `.abd/settings.json`: project-level Aboard settings.
- VS Code settings (`aboard.*`): user and profile defaults.

Example `.harness/config.json`:

```json
{
  "version": 1,
  "autoRun": { "provider": "chatgpt" }
}
```

Aboard freezes run-specific settings for recovery. New and resumed worker processes read the current launch configuration.

## Behavior and limits

- Aboard coordinates labeled issues, a `RUN` branch, and pull requests.
- AFK workers proceed when result and commit checks pass; HITL waits for your single clean acceptance commit.
- The final pull request stays open for review unless automatic merging is configured and succeeds.
- Requires a live Aboard-launched session; a denial message means no run was queued.

See the [Aboard guide](aboard.md) for setup and the [Aboard README](https://github.com/EmilienxD/harness/blob/main/apps/aboard/README.md) for full workflow diagrams.
