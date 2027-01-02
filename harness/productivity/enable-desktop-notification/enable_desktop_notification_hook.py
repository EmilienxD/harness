#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from desktop_notification import backend_available, send_notification


COMMAND = "/enable-desktop-notification"
PRODUCTS = {"claude": "Claude Code", "chatgpt": "Codex", "grok": "Grok Build"}


def _is_cursor_schema(payload: object) -> bool:
    return isinstance(payload, dict) and (
        "cursor_version" in payload or "conversation_id" in payload
    )


def _event_name(payload: dict) -> str:
    return str(payload.get("hook_event_name") or payload.get("hookEventName") or "")


def _session_id(payload: dict, provider: str) -> str | None:
    keys = ("session_id", "sessionId", "conversation_id") if provider == "grok" else ("session_id",)
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _block_prompt(reason: str, provider: str, cursor_schema: bool) -> dict:
    if provider == "grok" and cursor_schema:
        return {"continue": False, "user_message": reason}
    return {"decision": "block", "reason": reason}


def _allow_prompt(provider: str, cursor_schema: bool) -> dict:
    if provider == "grok" and cursor_schema:
        return {"continue": True}
    return {}


def invocation(payload: dict, provider: str) -> str | None:
    if (provider == "claude" and payload.get("hook_event_name") == "UserPromptExpansion"
            and payload.get("command_name") == COMMAND[1:]):
        return str(payload.get("command_args") or "").strip()
    event = _event_name(payload) if provider == "grok" else payload.get("hook_event_name")
    prompt_events = {"UserPromptSubmit", "beforeSubmitPrompt"} if provider == "grok" else {"UserPromptSubmit"}
    if event not in prompt_events:
        return None
    words = str(payload.get("prompt") or "").split(maxsplit=1)
    commands = {COMMAND}
    if provider == "chatgpt":
        commands.add("$" + COMMAND[1:])
    elif provider == "grok":
        commands.add("@" + COMMAND[1:])
    if words and words[0] in commands:
        return words[1].strip() if len(words) > 1 else ""
    return None


def session_state(provider: str, session: str) -> Path:
    root = Path(os.environ.get("HARNESS_STATE_DIR") or Path.home() / ".harness").expanduser()
    token = hashlib.sha256(session.encode("utf-8")).hexdigest()
    return root / "desktop-notification" / provider / f"{token}.json"


def preview(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def session_title(payload: dict, provider: str) -> str:
    session = _session_id(payload, provider) or ""
    if provider == "grok":
        for key in ("workspaceRoot", "workspace_root"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip() and Path(value).name:
                return Path(value).name
        roots = payload.get("workspace_roots")
        if isinstance(roots, list):
            for entry in roots:
                if isinstance(entry, str) and entry.strip() and Path(entry).name:
                    return Path(entry).name
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd.strip() and Path(cwd).name:
            return Path(cwd).name
        return session
    if provider == "chatgpt":
        root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
        path, identity, title_key = root / "session_index.jsonl", "id", "thread_name"
    else:
        transcript = payload.get("transcript_path")
        if not isinstance(transcript, str) or not transcript:
            return session
        path, identity, title_key = Path(transcript), "sessionId", "aiTitle"
    title = session
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get(identity) == session:
                    candidate = record.get(title_key)
                    if isinstance(candidate, str) and candidate.strip():
                        title = candidate
    except OSError:
        pass
    return title


def handle(payload: dict, provider: str) -> dict:
    event = _event_name(payload) if provider == "grok" else payload.get("hook_event_name")
    cursor_schema = provider == "grok" and _is_cursor_schema(payload)
    args = invocation(payload, provider)
    if args is not None:
        if args not in {"", "--disable"}:
            return _block_prompt(f"Usage: {COMMAND} [--disable]", provider, cursor_schema)
        session = _session_id(payload, provider)
        if not session:
            return _block_prompt(
                "Cannot enable notifications: session ID is unavailable.", provider, cursor_schema
            )
        path = session_state(provider, session)
        if args == "--disable":
            path.unlink(missing_ok=True)
            return _block_prompt(
                "Desktop notifications disabled for this session.", provider, cursor_schema
            )
        if not backend_available():
            return _block_prompt(
                "Cannot enable notifications: no desktop notification backend is available.",
                provider,
                cursor_schema,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
        return _block_prompt(
            "Desktop notifications enabled for this session.", provider, cursor_schema
        )

    if provider == "grok" and event in {"UserPromptSubmit", "beforeSubmitPrompt"}:
        return _allow_prompt(provider, cursor_schema)

    session = _session_id(payload, provider)
    stop_events = {"Stop", "stop"} if provider == "grok" else {"Stop"}
    if event not in stop_events or not session:
        return {}
    if provider == "grok":
        if str(payload.get("reason") or "").strip().lower() == "shutdown":
            return {}
        if str(payload.get("status") or "").strip().lower() == "aborted":
            return {}
    if not session_state(provider, session).is_file():
        return {}
    message = payload.get("last_assistant_message")
    if not isinstance(message, str) and provider == "grok":
        message = payload.get("lastAssistantMessage")
    if isinstance(message, str) and message.strip():
        body = preview(message, 240)
    elif provider == "grok" and str(payload.get("status") or "").strip().lower() == "error":
        body = "Turn failed."
    else:
        body = "Turn completed."
    title = preview(session_title(payload, provider), 64)
    send_notification(f"{PRODUCTS[provider]}: {title}", body)
    return {}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    provider = "grok" if "--grok" in args else "chatgpt" if "--chatgpt" in args else "claude"
    payload: object = {}
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            output = {}
        else:
            output = handle(payload, provider)
    except Exception as exc:
        cursor_schema = provider == "grok" and _is_cursor_schema(payload)
        if isinstance(payload, dict) and invocation(payload, provider) is not None:
            output = _block_prompt(
                f"Desktop notification command failed: {exc}", provider, cursor_schema
            )
        elif provider == "grok":
            print(f"Desktop notification failed: {exc}", file=sys.stderr)
            output = {}
        else:
            output = {"systemMessage": f"Desktop notification failed: {exc}"}
    print(json.dumps(output, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
