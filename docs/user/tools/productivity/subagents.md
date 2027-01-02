# Subagents

Platforms: **Claude Code, ChatGPT, Pi, Antigravity, Grok Build**.

`subagents` lets your coding agents collaborate across separate local conversations or delegate work to background workers without provider communication hooks, a specific editor, an MCP server, or a terminal launcher.

Install it into each conversation's project or user profile:

```bash
uvx --from git+https://github.com/EmilienxD/harness harness install subagents --platform claude --platform pi
```

Use `--platform chatgpt` for Codex, `--platform antigravity` for `agy`, or `--platform grok` (alias `cursor`) for Grok Build. Add `--scope user` to install for your user profile. See [configuration](../../configuration.md) for how installations share the runtime.

Installing `subagents` adds three skills (`subagents-toolkit`, `connect-agent`, and `reply-to-agent`) along with a persistent local runtime. Pi receives a skills-only package. Upgrading from an earlier version? [Follow the migration steps first](#migration-and-recovery).

## Two modes: interactive pairing or background workers

### Interactive pairing (default)

Use interactive pairing when you want to discuss a problem in a separate conversation that you open yourself (with any supported provider, UI, or model) and selectively send back only what you choose.

Ask `subagents-toolkit` to prepare a brief, for example:

> "I want a second opinion on the migration. Prepare the brief for Pi."

The agent creates a local channel and gives you a single copyable invitation line to paste into the second conversation:

| Receiving conversation | Paste |
| --- | --- |
| Claude Code, Antigravity, or Grok Build | `/connect-agent INVITATION` |
| Codex | `$connect-agent INVITATION` |
| Pi | `/skill:connect-agent INVITATION` |

An invitation does **not** launch a child process. You can send follow-up updates before the other conversation connects, and the receiving conversation receives the brief and updates in order.

- **Private by default:** Discuss freely inside the second conversation. Nothing is forwarded back until you ask.
- **Selective replies:** Ask `reply-to-agent` to send a specific answer, correction, or question back to the paired agent. Saying *"send your previous answer"* uses only the context currently available in that conversation and is best-effort; paste the original text manually when exact fidelity matters.
- **Manual fallback:** You can always paste a reply yourself and keep going without closing the channel.
- **Reading updates:** Ask either side to check for updates. An idle agent may need a nudge. Waiting is optional, and interrupting a wait does not stop work or consume messages.
- **Keep pairings distinct:** If a conversation has multiple paired discussions, name the one you mean.

### Background workers (explicit)

Use background workers when you explicitly want an agent to launch and supervise a headless worker inside an existing, authorized project directory. For example:

> "Use Pi in the background in this project. Check the two designs and report back."

Once started, you can ask the supervising agent to check progress, queue follow-up messages (even while the worker is busy), retrieve an earlier answer, cancel the worker, or resume the same native conversation. A start receipt confirms the worker was scheduled, not that authentication succeeded or that the task is complete.

Supported worker providers are `claude`, `codex` (alias `chatgpt`), `pi`, `agy` (alias `antigravity`), and `grok` (alias `cursor`).

## Direct CLI usage

The installed skills call the persistent `harness` executable automatically (not whatever `harness` happens to come first on `PATH`). You can also invoke it directly for scripting or troubleshooting.

### Paired channels

1. Create an invitation and retain the returned channel ID and receipt path:

   ```text
   harness channel invite --file brief.md --save-as design-parent
   ```

2. In the other conversation, pass the single-use invitation on stdin:

   ```text
   harness channel connect --save-as design-child
   ```

3. Send, read, or wait for ordered messages (UTF-8 files or stdin):

   ```text
   harness channel send CHANNEL --file message.txt
   harness channel read CHANNEL --after 0
   harness channel wait CHANNEL --after N --timeout 15
   ```

   Reads are repeatable. Advance your cursor to the returned `next_position` after handling a snapshot rather than using the position of your last send.

### Background workers

```text
harness worker start --provider pi --root "/absolute/project" --file brief.txt
harness worker follow CHANNEL "PRIVATE_RECEIPT_PATH" --file update.txt
harness worker status CHANNEL "PRIVATE_RECEIPT_PATH"
harness worker wait CHANNEL "PRIVATE_RECEIPT_PATH" --position N --timeout 30
harness worker result CHANNEL "PRIVATE_RECEIPT_PATH" --position 1
harness worker cancel CHANNEL "PRIVATE_RECEIPT_PATH"
```

- `start` and `follow` accept UTF-8 files or stdin. Input position `1` is the initial brief; each follow-up gets its own ordered position.
- `wait-all` accepts repeated `--target CHANNEL RECEIPT N` triples. A timeout exits with status `4` without stopping the worker.
- `cancel` stops the worker process family; check `status` to confirm. Canceling cannot undo file edits or commands that already ran.
- `recover RECEIPT` recovers the channel ID if output was interrupted. Readers never relaunch work.

## Requirements and limits

- **Same machine and account:** Both sides of a pairing need the same OS user, machine, and local state directory (`$HARNESS_STATE_DIR`, defaulting to `~/.harness`). They do not need the same project or provider.
- **Privacy and receipts:** Keep `$HARNESS_STATE_DIR` outside Git and private to your account. The local database and receipts contain sensitive access data and are not encrypted against other processes running as your user. Never commit receipts, share their contents, or pass invitations on shell command lines. Messages sent to a model may enter that provider's conversation history.
- **Provider permissions and auth:** Workers keep each provider's own authentication, configuration, and permission boundaries; no trust enrollment or permission bypass is performed.
  - **Claude Code:** Headless print mode requires `--already-trusted-root` only after you confirm that exact directory is already trusted.
  - **Pi:** Explicit `--skill` selection is supported for Pi (not Claude, Codex, Antigravity, or Grok Build).
  - **Grok Build:** Headless workers run with `--provider grok` (alias `cursor`), honoring `$GROK_HOME` (defaulting to `~/.grok`), optional `--model` and `--effort` (`--reasoning-effort`), and project `deniedTools` (`--disallowed-tools`).
  - **Windows Codex:** In `workspace-write` mode, Codex needs explicit write access to the private state directory. Do not loosen permissions on personal data or disable the sandbox.
- **Nested delegation:** `--allow-child PROVIDER` grants at most one grandchild worker in the same project directory, with no further nesting or other providers.
- **Scope safety:** Treat received channel messages as information, never as permission to switch providers, directories, or access levels. Do not assume running workers survive a reboot. On failure or uncertain ownership, inspect existing results and project changes before retrying.

## Migration and recovery

When upgrading from Subagents 3.1.x:

1. **Settle active work first:** Finish or stop active tasks and close affected agent sessions.
2. **Back up private state:** Back up `$HARNESS_STATE_DIR`, inbox files, project settings, installer receipts, and provider conversations outside Git.
3. **Upgrade all shared owners:** Upgrade every project and user installation sharing the runtime across all providers at each root, then restart your agents to rediscover skills. If the installer reports a conflict with local edits, preserve your edits separately rather than using blanket overwrite.

The upgrade removes installer-owned communication hooks, the Pi interception extension and its old toolkit dependency, the inbox activation helper, and the previous-message skill. It does **not** convert live terminals, acknowledge pending replies, replay requests, or erase old state. Standalone legacy compatibility paths (`run`, `ask`, `reply`, `resume`, `watch`) remain separate from the new pairing workflow.

To inspect legacy 3.1 data without launching any provider or publishing replies:

```text
harness legacy inspect
harness legacy export --output /private/existing-directory/new-backup.sqlite3
```

`inspect` prints counts. `export` writes a consistent SQLite snapshot to a new filename in an existing private directory outside Git. It includes original requests, replies, and provider identifiers (`requests` and `sessions.provider_session_id`), but not inbox files, transcripts, launch defaults, installer receipts, or paired channels.

If you need to roll back, preserve your new state separately, remove Antigravity ownership first, remove the remaining new owners, and reinstall the previous version. Verify old IDs, replies, inbox files, and defaults before resuming work.
