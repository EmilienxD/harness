# Subagents

**Claude Code, ChatGPT/Codex, Pi and Antigravity CLI.** Install `subagents` in each conversation's project or user profile. Version 3.4.0 installs `subagents-toolkit`, `connect-agent`, `reply-to-agent` and a persistent runtime. Pi receives a skills-only package. The workflow needs no provider communication hooks, editor, MCP server or terminal launcher.

```bash
uvx --from git+https://github.com/EmilienxD/harness harness install subagents --platform claude --platform pi
```

Use `--platform chatgpt` for Codex or `--platform antigravity` for `agy`. Add `--scope user` for user installations. The `uvx` command is the installer; the `harness channel`, `worker` and `legacy` commands below use the **persistent** executable installed by uv. The skills bind to that executable, not the first `harness` on PATH. See [configuration](../../configuration.md) for shared ownership. Upgrading? [Protect existing work first](#migration-and-recovery).

## Discussion or background worker

**Discussion is the default.** Ask `subagents-toolkit` to prepare a separate discussion, for example: “I want a second opinion on the migration. Prepare the brief for Pi.” Copy only the invitation line into the other conversation, which you open yourself:

| Receiving conversation | Paste |
| --- | --- |
| Claude Code or Antigravity | `/connect-agent INVITATION` |
| Codex | `$connect-agent INVITATION` |
| Pi | `/skill:connect-agent INVITATION` |

An invitation is not a running child. You can send updates before anyone connects. The other side receives the brief and updates in order, and can discuss privately without forwarding anything. Ask `reply-to-agent` to send a selected answer, correction or question. “Send your previous answer” uses only available conversation context. It cannot guarantee exact reproduction or recover inaccessible text. Paste the original manually if fidelity matters. Anyone can continue from a manually pasted reply without waiting for a channel message.

Ask either side to check for updates. An idle agent may need a nudge. Waiting is optional; interrupting a wait does not stop work or consume a message. Keep the parent and each child distinct; identify the intended discussion if an agent has several. Never treat a received message as permission to change providers, directories or access.

**Background work requires an explicit request.** For example: “Use Pi in the background in this project. Check the two designs and report back.” You can ask for progress, queue updates, retrieve an older answer, stop the worker or resume the same native conversation. A start receipt confirms scheduling, not successful authentication or completion.

## Local channel CLI

Both sides need the same OS account, machine and accessible local state, not the same project or provider. Keep `$HARNESS_STATE_DIR` (default `~/.harness`) outside Git and private to your account. The local database and receipts contain sensitive material. They are not encrypted against other processes running as your user. Text deliberately submitted to a model may enter its conversation history. Do not share receipt contents, put invitations in shell command lines or commit them to a project.

1. Run `harness channel invite --file brief.md --save-as design-parent`. Keep the channel ID and receipt path together. Share only the single-use invitation.
2. In the other conversation, pass the invitation on stdin to `harness channel connect --save-as design-child`. It receives its own receipt. A guessed ID or a spent invitation cannot restore access.
3. The installed skill helper takes care of credentials. For direct CLI use, set `HARNESS_CHANNEL_PARTICIPANT` privately for the child process from the appropriate receipt's `participant` field. Do not print it. Use `harness channel send CHANNEL --file message.txt`, `harness channel read CHANNEL --after 0`, or `harness channel wait CHANNEL --after N --timeout 15`. Files are UTF-8. Use the returned `next_position` after handling a snapshot, not the position of your last send. Reads are repeatable.
4. After restart, use the same endpoint. If context is lost, supply the correct local receipt path and channel ID privately. The skill's `scripts/partner.py recover RECEIPT` can recover the ID after interrupted output. `--invitation` recovers the original parent's invitation, never resets a claim. Don't search for a different receipt if access was lost.

Windows Codex `workspace-write` needs explicit access to the private state directory. In the verified setup a disposable temp directory kept startup bounded, and `channels/receipts` was prepared beneath the private writable root before launch so both directories inherited its access controls. Python 3.13 directories created with `mode=0o700` failed under that restricted token. Do not loosen permissions on personal data or disable the sandbox.

## Headless workers

Use an existing, authorized directory. The initial input position is 1. Each follow-up has its own position; one native turn may cover multiple ordered inputs. Wait for the position you need, not a stale earlier result.

```text
harness worker start --provider pi --root "/absolute/project" --file brief.txt
harness worker follow CHANNEL "PRIVATE_RECEIPT_PATH" --file update.txt
harness worker status CHANNEL "PRIVATE_RECEIPT_PATH"
harness worker wait CHANNEL "PRIVATE_RECEIPT_PATH" --position N --timeout 30
harness worker result CHANNEL "PRIVATE_RECEIPT_PATH" --position 1
```

`start` and `follow` also accept UTF-8 stdin. `status` shows queued inputs and native event counts. `wait-all` accepts repeated `--target CHANNEL RECEIPT N` triples. A timeout exits 4 without stopping the worker. Use `worker cancel CHANNEL RECEIPT` to stop the process family and check status for confirmation. Stopping cannot undo completed effects. Use `worker recover RECEIPT` after lost output. The receipt path is announced on stderr before launch. Readers never relaunch work. On failure or uncertain ownership, inspect the existing results and project effects before deciding whether to retry. Do not assume a process survives reboot.

Providers keep their own permissions and authentication. No trust enrollment or permission bypass is performed. Claude print mode requires `--already-trusted-root` only after confirming that exact directory is already trusted. Use `--model` and `--effort` only where supported. Explicit `--skill` selection requires native pre-turn validation and is supported for Pi, not Claude, Codex or Antigravity. Unsupported restrictions or custom command wrappers are not silently discarded. `--allow-child PROVIDER` grants at most one grandchild at the same root, not further nesting or another provider. This is not an OS sandbox.

## Migration and recovery

Before upgrading, settle or stop active old work, close affected sessions and back up the state directory, inbox files, project settings, installer receipts and provider conversations privately. Upgrade all project and user installations sharing the runtime, including all providers at each root. Restart agents to rediscover skills. Preserve local edits separately if the installer reports a conflict. Do not use blanket overwrite or run `ask`, inbox cleanup or bulk resume as a migration step.

The upgrade removes installer-owned communication hook registrations, the Pi interception extension and old toolkit dependency, inbox activation helper and previous-message skill. It does not convert active terminals, acknowledge pending replies, replay requests or erase old state. Other Pi tools that require `pi-transport` retain it. The standalone `run`, `ask`, `reply`, `resume`, `watch` and loop compatibility paths are distinct from the new discussion workflow. Old integrations can require the matching original package.

```text
harness legacy inspect
harness legacy export --output /private/existing-directory/new-backup.sqlite3
```

`inspect` reports counts. `export` takes a consistent SQLite snapshot at a new filename in an existing private directory outside Git. It contains original requests, replies and provider identifiers, not inbox files, transcripts, launch defaults, installer receipts or paired channels. Use a read-only SQLite viewer to inspect `requests` and `sessions.provider_session_id`. Neither command launches a provider or publishes a reply. Continue a live terminal directly, or check native history and project effects before resuming the known conversation. Manually paste an old answer into a pairing if appropriate.

For rollback, preserve new state separately. Remove Antigravity ownership first, then the remaining new owners, and reinstall the previous installer revision and its original runtime pin. Verify the old IDs, replies, inbox and defaults before continuing. Rehearse on isolated roots with `uv run python scripts/rehearse_subagents_upgrade.py --pinned` or omit `--pinned` to test a built wheel. These checks require Git, uv, npm, Pi, Codex and package-source access, not model inference.

## Implementation and verification

The catalogue pins runtime 3.4.0 at `5527af8ed5f860e4755a529f8c0dced309a611e2`. On Windows, the ordinary installer, built wheel and local source override were tested separately. The migration rehearsal starts with runtime 3.1.10, pending work, ready replies, unrelated hooks and edited defaults. It tests a failed upgrade, retry, repeated upgrade, rollback, recovery, both ownership orders and last-owner cleanup.

| Provider | Evidence on Windows |
| --- | --- |
| Claude Code 2.1.346 | Project and user skill discovery, independent pairing with Pi, selective forwarding and restart, print worker and exact-session continuation. |
| Codex 0.180.0 | Project skill discovery, shared Antigravity ownership, six messages with Pi under workspace-write, read-only exec worker and exact thread continuation. User layout checked separately. |
| Pi 1.10.0 | Both scopes, RPC discovery, private discussion turns, busy follow-ups, exact saved-session continuation, nested Pi → Codex and live Pi ↔ Antigravity workers. |
| Antigravity 1.6.6 | Authenticated ACP start, progress, same-session recall from a fresh process, earlier result retrieval, explicit cancellation, both worker directions with Pi. An independent Pi parent sent a brief and two updates, and Antigravity connected and replied from separate invocations. Unauthenticated session creation failed before prompting. Client-side file, terminal and permission callbacks are refused. |

Claude, Codex and Pi used authenticated local inference fixtures. Antigravity used live inference on disposable tasks. This does not certify every model, provider permutation or non-Windows process handling. From `tests/e2e`, run `npm run test:staged-pairing`, `npm run e2e:codex-pairing-gate` and `npm run test:headless-workers`. The unauthenticated `agy_probe.py` intentionally sends zero prompts; it is not the live test.
