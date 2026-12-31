# Copy all

Platforms: **Pi**.

Copy all user and assistant messages from the current session branch to your clipboard with a single command.

## Install

```bash
harness install copy-all --platform pi
```

Add `--scope user` to use it across projects. Restart Pi or run `/reload` after installing.

See [Get started](../../getting-started.md) for installation options.

## When to use it

Use `copy-all` when you want to paste a clean transcript of the conversation into an issue, document, email, or another tool without tool call noise.

## How to use it

Run **`/copy-all`**. If the agent is still responding, the command waits until it becomes idle before copying.

## What gets copied

- User and assistant text messages from the active session branch, labeled by role (`USER:` / `ASSISTANT:`) and separated by `---`.
- Images appear as `[image]`.
- Tool messages are excluded.
- If the branch has no user or assistant messages, Pi shows a short notification and leaves the clipboard unchanged.

