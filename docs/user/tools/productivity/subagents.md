# Subagents

Platforms: **Claude Code, ChatGPT, Pi**.

Install with `harness install subagents`. See [Get started](../../getting-started.md) for provider and scope options.

**Choose the matching workflow.** The ordinary catalogue still installs **3.1.14** and
its pinned **3.1.10** runtime. Its hooks and visible-child workflow are described below.
The **3.4.0 installed candidate** has three different skills, no communication hooks,
and no published runtime pin.

## Installed candidate: discussion or background worker

**Discussion (default).** Ask the toolkit to prepare a brief, then give updates even
before anyone connects. Paste the one line the toolkit gives you into an independently
opened child, for example `/connect-agent INVITATION` in Claude,
`$connect-agent INVITATION` in Codex or `/skill:connect-agent INVITATION` in Pi.
The invitation is private and can be claimed only once. The receiver gets the brief and
all earlier updates in order. Discuss privately, then say, for example,
"Send the second option and its rationale to the parent." Nothing else is forwarded.
For an exact earlier answer, manually copy and paste it. Ask either side to read later
or recover its endpoint after restart. Waiting is optional; interrupting a wait does not
stop work, close the discussion or acknowledge a message. An idle agent may need a nudge.

**Background work (explicit).** For example: "Use Pi in the background on this project.
Check the two designs and report back." The parent need not use Pi. Use the same
receipt for status, follow-ups, cancellation or same-session continuation; see the
headless worker commands below. Do not retry an uncertain provider action until you
have checked its effects. Keep each provider's normal permissions and auth. No editor
or MCP server is needed. Both sides need the same OS account, local state and file
access, not the same project or provider.

## Migration rehearsal and legacy recovery

To reproduce installation **without touching your settings**, run
`uv run python scripts/rehearse_subagents_upgrade.py` from this checkout. It builds
the old installer, fetches the real immutable legacy runtime, builds the candidate
installer and runtime wheels, and uses temporary provider homes, uv tools, projects and
receipts. It needs Git, uv, npm, Pi, Codex and access to public package sources. It never prompts
a provider. The generated local catalogue installs only the three skills and support
files, including Codex-only metadata and a skills-only Pi npm package. Existing
`pi-transport` consumers keep their dependency. Other tools inherit the ordinary
catalogue and existing pins. Keep this rehearsal separate from your working install.

Before any future cutover, settle or stop old activities and keep backups outside your
repositories. Do **not** run `ask`, inbox cleanup, or a bulk resume as a migration step.
From a separately installed 3.4.0 persistent runtime with the intended state root:

```text
harness legacy inspect
harness legacy export --output /private/existing-directory/new-backup.sqlite3
```

The first command reports counts only. The second takes a consistent SQLite snapshot
at a **new filename in an existing private directory outside Git**. It contains original
replies, request records, provider conversation identifiers and potentially sensitive
text. Do not post it or sync it to a shared drive. Protect the directory with OS
permissions. Read the snapshot with a read-only SQLite viewer: inspect `requests` for
pending work and ready replies, then `sessions.provider_session_id` for the provider's
original conversation. No inspection or export processes a request, acknowledges a
reply or contacts a provider. The copy does **not** include inbox files, provider
transcripts, launch defaults, installer receipts or newly paired channels.

Leave those originals in place. Separately back up the old state directory, project
configuration, and the relevant provider's saved conversations while they are quiescent.
Do not export credentials or settings to a collaborator. If still running, continue in
the original terminal. Otherwise check the provider's history and project effects before
deciding whether to resume the known conversation. Manually paste a selected old reply
into a new pairing if desired. Neither a live terminal nor a pending action is automatically
converted. On a conflict, preserve the edited file separately before deciding which
version to use; never solve it by blanket overwrite.

**Rollback:** in the isolated rehearsal, remove the preview-only Antigravity owner
first, remove remaining candidate owners, reinstall the original catalogue with its
immutable runtime pin, then verify the original IDs, replies, inbox and defaults
before any manual continuation. The fixture rolls forward a second time without
replaying work. Keep both versions' state/receipts and provider sessions if you
need to restore a real machine. No unattended in-place rollout is authorized here.

## Installed acceptance on Windows: verified boundaries

| Provider | Hook-free installation | Native evidence (no external inference) |
| --- | --- | --- |
| Claude Code 2.1.346 | Project and disposable user homes | Independently opened sessions discovered all three installed skills at both scopes; ordered discussion with Pi, selective forwarding and restart. Print worker completed and resumed its exact conversation. |
| Codex 0.180.0 | Project/user files; shared project ownership with Antigravity; Codex-only metadata | Project skill metadata discovery; native exec worker completed and resumed its thread. An installed project parent exchanged six durable messages with an independent Pi child in workspace-write mode. User-scope discovery was not certified. |
| Pi 1.10.0 | Project and user npm package, three declared skills, no extensions | Project and user RPC discovery and actual installed helpers; Claude/Pi exchange; native RPC worker, busy follow-ups and exact saved-session continuation. |
| Antigravity (`agy`) | Shared project/private user roots and helper execution only | Isolated native ACP initialized; unauthenticated `session/new` returned `-32000` before any prompt. No authenticated pairing, successful worker, resume or parent/child direction is certified. |

The migration fixture demonstrates conflict/retry, recovery with no replay, both removal
orders for shared skills, user configuration retention, last-owner runtime cleanup,
and rollback to the immutable old runtime. Native workers use three simultaneous
providers and a Pi-to-Codex nested case. The real CLI journeys use deterministic
authenticated **loopback inference only**. Manual developer judgment, real model
authentication, a complete four-provider interactive/automatic matrix and non-Windows
certification remain open. No published candidate runtime pin exists. **Do not cut
over or retire the legacy package** until all of these release gates are reviewed.

## Ordinary release: when to use it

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


## Interactive pairing preview (isolated installation only)

The normal catalogue installation above still uses the original skills and hooks. This source preview stages three shared skills without installing hooks, starting a terminal, or changing provider settings. Use a disposable project and isolated provider configuration, not an existing installation. It is not the automatic worker launcher.

From the checkout, install the persistent runtime into a private virtual environment as described above; use its absolute executable path. Then stage the preview into each conversation's **empty native skills root**, for example:

```text
python harness/productivity/subagents/staged/stage.py --provider claude --runtime "<venv>/Scripts/harness.exe" --skills-root "<parent-project>/.claude/skills"
python harness/productivity/subagents/staged/stage.py --provider pi --runtime "<venv>/Scripts/harness.exe" --skills-root "<child-project>/.pi/skills"
```

On POSIX use `<venv>/bin/harness`. Use the same absolute `HARNESS_STATE_DIR` outside both projects, and open each agent independently. Keep the provider's ordinary file/tool permissions. The staging script binds the executable and places the shared operations reference and helper beside each installed skill. Codex's project root for skills is `.agents/skills`; select `--provider chatgpt` for its metadata.

1. Ask the parent to prepare a separate discussion. It gives you **one invitation**, not a running child. Choose your child UI and open it yourself. In Pi, for example, paste the supplied `/skill:connect-agent …` line. The child sees the brief and all updates already saved.
2. Talk privately for as long as you like. Ask the child to send just a question, answer or correction. “Send your previous answer” uses only the answer available in this chat; it cannot extract a transcript or promise identical formatting. For exact text, copy and paste it yourself.
3. You can ask the parent for history, send another question, cancel a wait or continue from a manually pasted answer. No acknowledgement is required. “Saved” does not mean an idle peer has seen it. Prompt that peer to read when needed.
4. To resume after losing context, keep the **private receipt path and channel ID for your side** on the same machine and local state. Ask the agent to recover that pairing. It reads through the runtime without displaying the credential. Do not send receipts to your peer. A spent invitation cannot recreate a lost participant credential.

**Verified boundary:** the focused journey connects independently started Claude Code 2.1.346 and Pi 1.10.0 with separate disposable projects/profiles, native tools and loopback inference. It checks native discovery of all three skills in both providers, installed-script execution, pre-claim updates, unsent turns, explicit replies/corrections, manual continuation and restarted access against ordered, persisted history. These are deterministic model fixtures, not a measure of a live model's judgment. The CLI and skill-helper tests also exercise multiple and nested channels, denied claims, lost context and interrupted waiting. The independent Codex → Pi project journey also passed with a disposable temp directory and a private writable state root. On Windows, prepare `channels/receipts` beneath that root before starting Codex so both directories inherit the root's access controls. Python 3.13 directories created with `mode=0o700` failed under the restricted token. Do not broaden access to personal state to make this work. Antigravity's earlier isolated ACP check reached initialization, not an authenticated working session.

**Repeat:** from `tests/e2e`, run `npm run test:staged-pairing`; from the checkout run `uv run pytest -q tests/unit/test_staged_pairing.py tests/unit/test_channel_cli.py`. Set `HARNESS_CHANNEL_TEST_BINARY` to an installed persistent executable to run against that build. Otherwise the staging tests install the checkout runtime in a temporary environment. Pairing never launches a process or falls back to the old interactive transport.

## Headless workers (source runtime 3.3.0 candidate)

Use the **persistent** executable installed from this checkout, not the catalogue installer or a launcher wrapper. Staging the toolkit as described above also binds its `scripts/worker.py` helper to that executable. Nothing here changes the shipped installer pin or retires the legacy workflow.

For example, after the developer has chosen Pi and the existing project:

```text
harness worker start --provider pi --root "/absolute/project" --file brief.txt
harness worker follow CHANNEL "PRIVATE_RECEIPT_PATH" --file update.txt
harness worker status CHANNEL "PRIVATE_RECEIPT_PATH"
harness worker wait CHANNEL "PRIVATE_RECEIPT_PATH" --position N --timeout 30
harness worker result CHANNEL "PRIVATE_RECEIPT_PATH" --position 1
```

Start and follow also accept UTF-8 stdin. Save the private path and public channel ID. The initial position is 1; each follow returns its own position. A start receipt means a supervisor was reserved, not that the provider authenticated or answered. Status reports queued input, run coverage and an event count without raw provider output. Only a native successful terminal result is published to the channel. The ordered history, including old answers, remains on this machine after the CLI exits. A single native continuation may cover several busy follow-ups, in order. Use `wait-all --target CHANNEL RECEIPT N` with repeated targets for multiple results.

**Recovery.** Reread a particular input's answer with `result`, or use `recover "PRIVATE_RECEIPT_PATH"` if start stdout was lost: the start command announces that path on stderr first. Do not list or inspect other receipts. If both outputs and the path are lost, the channel name alone does not restore access. A wait timeout (exit 4) or interrupted wait does not stop work. Explicit `cancel CHANNEL RECEIPT` requests termination of that process family; poll status until confirmed. Cancellation does not undo earlier effects. A failed or uncertain run stops the queue with its history intact. If a supervisor's identity cannot be verified after a crash, check existing results and project effects before deciding with the developer what to do. Readers never restart it; there is no automatic replay or cross-reboot wake-up promise.

**Authorization.** Use the exact provider, project and scope the developer approved. There is no trust enrollment, permission grant or automatic substitution. Claude print mode has no trust dialog: `--already-trusted-root` requires the developer's confirmation that this exact root is already trusted. Native restrictions remain the provider's and OS's responsibility. Do not translate a restriction to a more permissive provider. Project/user Harness model, effort and Claude denied-tool defaults are retained; unsupported custom command wrappers are rejected. An explicit `--allow-child PROVIDER` grants at most one grandchild at the same root, not access to the parent receipt, permission for other providers, or further descendants. No such grant is implicit. This is not a sandbox against processes with the same OS privileges.

| Candidate | Verified boundary on Windows |
|---|---|
| Claude Code 2.1.346 | Native print JSONL, successful result, exact-session continuation; explicit skill selection refused until pre-turn validation exists. |
| Codex 0.180.0 (`codex` or `chatgpt`) | Native exec JSONL, read-only fixture configuration, thread ID and exact resume; missing auth fails; explicit skill selection refused. |
| Pi 1.10.0 | Native RPC state/model/skill discovery, terminal settlement, exact saved-session continuation. Requested named skills are verified in the receiving process before prompting. |
| Antigravity (`agy`) | Restricted ACP candidate: initialization verified, but a disposable unauthenticated `session/new` returned -32000. No prompt sent. Native successful turn, settings and resumption are **not verified**; protocol fixtures are not live acceptance. Client-side file, terminal and permission callbacks are refused. |

Real CLI tests replace only inference with authenticated loopback endpoints. They exercise three concurrent providers, Pi → Codex nested execution, busy/racing updates and re-reading old answers from fresh processes. No personal auth or live inference was tested. Windows process-family cancellation additionally uses a deterministic native npm-style shim and an actual child with a delayed side effect. POSIX process-group behavior is implemented but not certified by this Windows run. For acceptance: `npm run test:headless-workers` and `npm run test:staged-pairing` from `tests/e2e`; `uv run pytest -q tests/unit/test_headless_workers.py` and `uv run python tests/e2e/tools/headless-workers/agy_probe.py` from the checkout. Do not remove the legacy route on this evidence alone.
