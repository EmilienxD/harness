# Subagents

Platforms: **Claude Code, ChatGPT, Pi**.

Install with `harness install subagents`. See [Get started](../../getting-started.md) for provider and scope options.

## When to use it

Delegate a focused task without losing the conversation when the first answer arrives. Use a visible child session when you want to participate. Use automatic mode for background work. Continue an earlier child conversation rather than explaining the task again.

## Start delegated work

Invoke the toolkit and describe the task you want to delegate:

| Agent | Command |
| --- | --- |
| Claude Code | `/subagents-toolkit` |
| ChatGPT | `$subagents-toolkit` |
| Pi | `/skill:subagents-toolkit` |

Specify the child provider if you have a preference. Supported choices are `claude`, `chatgpt`, and `pi`. Ask for `mode: auto` to run in the background. The default is `mode: interactive`.

Name a child skill only when you want that specific workflow. Install it separately for the child provider. Choose model and effort independently of the skill.

## Return a result

In an interactive child, use `reply-to-agent` to return its next successful response. On Pi, `/reply-to-agent-with-previous-message` returns the previous answer without generating a new one. Automatic children return their results when finished. A parent can receive results while working or waiting.

## Continue and inspect work

Ask the toolkit to resume `agent-i`, using the child's identifier and your follow-up request. Resuming retains the provider, mode, model, effort, working directory, and conversation. Use `harness watch <session-id|agent-i>` to follow background progress. Add `--once` to show progress recorded so far.

## Persistent commands

```text
harness run --provider claude|chatgpt|pi [initial prompt]
harness ask <session-id>
harness reply
harness resume <session-id|agent-i> [next message...]
harness watch [session-id|agent-i] [--once]
```

`run` opens an independent visible session. `ask` processes delegation requests for a parent. `reply` prepares an interactive child to return its next successful answer. These commands manage conversations. They are separate from tool installation.

## Before you start

Install and authenticate each provider you want children to use. Restart your agent after installing the tool. Use [Configuration](../../configuration.md#agent-launches) to customize launch defaults. Install child skills separately. Missing requested skills stop the launch.

In a fresh worktree, an interactive Pi child can install its declared Harness Subagents package on first launch if the local package archive is still available. You don’t need to open Pi there first. Pi’s normal project trust and offline settings still apply. Pi background children need trusted project resources or a user-scope installation for nested delegation.

## Local channel CLI (source runtime 3.2.0+)

This is the local transport for two independently opened conversations. It does not launch a child or replace the shipped skills yet. The catalogue still pins the earlier runtime. For this gate, install `harness/productivity/subagents/runtime` from this checkout into a private virtual environment with `uv pip install --python <venv-python> ./harness/productivity/subagents/runtime`. Invoke that environment's **harness executable**, not the repository-root `uv run harness` installer. Check `harness --version` and `harness channel --help`.

Both processes use the same OS user and local state, not the same working directory or provider. The default database is `~/.harness/channels/history.sqlite3`; for isolation set `HARNESS_STATE_DIR` to the same **absolute directory outside any repository** in both processes. No provider settings, service, network or hooks are needed.

1. Parent: run `harness channel invite --file brief.md --save-as design-parent`. Capture its JSON and share **only** the `invitation`. The output also gives the public `channel` and the path of a private receipt. You can already send updates.
2. Child: pass the invitation as one ASCII line on **stdin** to `harness channel connect --save-as design-child` (never put it in argv). Exactly one claim succeeds. The child gets its own receipt for the same channel.
3. For each later command, read **your own** receipt locally. Pass its `participant` as `HARNESS_CHANNEL_PARTICIPANT` to just the runtime process; use its public `channel` as the argument. Do not pass credentials to another child or provider. Choose what to communicate; nothing in private discussion is forwarded automatically.

```text
harness channel read <channel>
harness channel send <channel> --file correction.md
harness channel read <channel> --after 3
harness channel wait <channel> --after 3 --timeout 15
```

- **Payload:** `invite` and `send` take a UTF-8 file or raw UTF-8 stdin. Newlines (including CRLF), indentation and trailing whitespace are preserved. A send returns its `position`, not a read cursor.
- **Reading:** `--after` is exclusive, initially 0. Read returns all messages in order, including your own. Wait checks immediately and returns all **incoming** messages available in one snapshot, never your own. Both return `next_position`, the snapshot's highest position including any skipped own sends. A later commit belongs to the next suffix. Advance your cursor only after receiving and handling the full JSON. Repeating an old position is safe; no operation acknowledges or consumes messages.
- **Waiting:** omit the timeout to wait indefinitely, or use 0 for an immediate check. Exit 0 means success; 4 is a timeout with an empty snapshot on stdout. Errors are JSON on stderr: 2 invalid input/cursor, 3 denied or already claimed, 1 I/O, 130 interrupted (where the OS delivers Ctrl+C). Ending a wait never stops other work or alters history.
- **Recovery:** use a fresh `--save-as` label for each endpoint. The runtime exclusively creates `channels/receipts/channel-<label>.json` under the state root and flushes it **before committing** invite/claim. A write failure does not spend the invitation. If stdout was lost, reuse that receipt; if interrupted before commit, the receipt might not authorize access yet. Retry an unclaimed invitation with a fresh label. Without `--save-as`, the only copy of the new participant credential is in the bootstrap JSON: losing that output can strand that endpoint. An already claimed invitation cannot replace it. A receipt label or channel ID is not a credential, and there is no CLI for listing other participants' receipts.
- **Privacy:** protect the state directory and receipts under your OS account. The database stores message text locally, not encrypted. It stores hashes of credentials; optional private receipts store the credentials themselves. Routine sends, reads and waits never print credentials. Nothing expires; only explicit removal of state erases history. Keep receipts, invitation lines, message output and your backups out of repositories and logs. Local processes with your OS privileges are not isolated from each other.

To repeat the installed-runtime acceptance checks, set `HARNESS_CHANNEL_TEST_BINARY` to the absolute path of the installed executable and run `uv run pytest -q tests/unit/test_channel_cli.py` from the checkout. The tests use independent clients and disposable state, not authenticated provider sessions.
