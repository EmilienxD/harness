#!/usr/bin/env python3
"""Antigravity PreInvocation/Stop adapter for session-scoped desktop notifications.

Reuses the shared OS notification backends in `desktop_notification.py`.
`/enable-desktop-notification [--disable]` is intercepted in `PreInvocation`
with `terminationBehavior: "terminate"` so toggling costs zero model turns.
`Stop` delivers at most one notification on final top-level settlement
(`fullyIdle == true`, top-level conversation, excluding custom-hook stops) and
never blocks turn completion if OS notification delivery fails.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from desktop_notification import backend_available, send_notification


COMMAND = "/enable-desktop-notification"
TRANSCRIPT_TAIL_BYTES = 64 * 1024
LIMIT_REASONS = frozenset({
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
})


def preview(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def session_state(conversation_id: str) -> Path:
    root = Path(os.environ.get("HARNESS_STATE_DIR") or Path.home() / ".harness").expanduser()
    token = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()
    return root / "desktop-notification" / "antigravity" / f"{token}.json"


def _write_state(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_state(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _is_top_level(payload: dict[str, Any]) -> bool:
    conv_id = payload.get("conversationId")
    if not isinstance(conv_id, str) or not conv_id.strip():
        return False
    root_id = payload.get("rootConversationId")
    if isinstance(root_id, str) and root_id.strip() and root_id != conv_id:
        return False
    return True


def _terminate(message: str) -> dict[str, Any]:
    return {
        "injectSteps": [
            {"errorMessage": {"userMessage": message}},
            {
                "systemMessage": {
                    "systemMessage": (
                        f"The preceding {COMMAND} command was already intercepted and handled "
                        f"by the desktop-notification hook ({message}). Do not treat it as an "
                        "unfulfilled request and do not read enable-desktop-notification/SKILL.md; "
                        "respond normally to subsequent user messages."
                    )
                }
            },
        ],
        "terminationBehavior": "terminate",
    }


def parse_command(payload: dict[str, Any]) -> str | None:
    if payload.get("hookEventName") != "PreInvocation":
        return None
    if payload.get("invocationNum", 0) != 0:
        return None
    raw = str(payload.get("lastUserInput") or "").strip()
    if not raw:
        return None
    words = raw.split(maxsplit=1)
    if words[0] != COMMAND:
        return None
    return words[1].strip() if len(words) > 1 else ""


def _read_transcript_summary(transcript_path: Any) -> tuple[int | None, str | None, str | None]:
    """Read only the bounded tail of transcript_full.jsonl without retaining it.

    Returns `(latest_step_index, latest_response_id, latest_response_text)` where
    `latest_response_text` is only taken from a model response after the latest
    user input so an aborted or empty turn never recycles an older turn's reply.
    """
    if not isinstance(transcript_path, str) or not transcript_path.strip():
        return None, None, None
    path = Path(transcript_path)
    if not path.is_file():
        return None, None, None
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > TRANSCRIPT_TAIL_BYTES:
                handle.seek(size - TRANSCRIPT_TAIL_BYTES)
                handle.readline()  # discard partial leading line
            chunk = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None, None, None

    latest_step: int | None = None
    latest_user_step: int = -1
    latest_response_id: str | None = None
    latest_response_text: str | None = None
    latest_response_step: int = -1

    for line in chunk.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        step = record.get("step_index")
        if isinstance(step, int):
            latest_step = step if latest_step is None else max(latest_step, step)
        rec_type = record.get("type")
        if rec_type == "USER_INPUT":
            if isinstance(step, int):
                latest_user_step = max(latest_user_step, step)
            else:
                latest_user_step += 1
            # Reset response candidate when a newer user input appears.
            latest_response_text = None
            latest_response_id = None
        elif rec_type == "PLANNER_RESPONSE" and record.get("source") == "MODEL":
            content = record.get("content")
            resp_id = record.get("response_id")
            if isinstance(step, int):
                if step < latest_user_step:
                    continue
                latest_response_step = step
            if isinstance(resp_id, str) and resp_id.strip():
                latest_response_id = resp_id.strip()
            if isinstance(content, str) and content.strip():
                latest_response_text = content.strip()
    if latest_response_step != -1 and latest_response_step < latest_user_step:
        latest_response_text = None
    return latest_step, latest_response_id, latest_response_text


def _session_title(payload: dict[str, Any], conversation_id: str) -> str:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        name = Path(cwd).name
        if name:
            return preview(name, 64)
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list):
        for entry in workspaces:
            if isinstance(entry, str) and entry.strip():
                name = Path(entry).name
                if name:
                    return preview(name, 64)
    return preview(conversation_id, 64)


def _format_body(termination_reason: str, error_text: str, response_text: str | None) -> str:
    if termination_reason == "ERROR" or error_text:
        return f"Turn failed: {preview(error_text, 220)}" if error_text else "Turn failed."
    if termination_reason == "USER_CANCELED":
        return "Turn canceled."
    if termination_reason in LIMIT_REASONS:
        if response_text:
            return f"Turn stopped ({termination_reason}): {preview(response_text, 180)}"
        return f"Turn stopped ({termination_reason})."
    if response_text:
        return preview(response_text, 240)
    return "Turn completed."


def handle(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}

    arg = parse_command(payload)
    if arg is not None:
        conv_id = payload.get("conversationId")
        if not isinstance(conv_id, str) or not conv_id.strip():
            return _terminate("Cannot enable notifications: conversation ID is unavailable.")
        if not _is_top_level(payload):
            # Ignore child/subagent invocations so subagents cannot toggle parent or child state.
            return {}
        if arg not in {"", "--disable"}:
            return _terminate(f"Usage: {COMMAND} [--disable]")
        state_path = session_state(conv_id)
        if arg == "--disable":
            state_path.unlink(missing_ok=True)
            return _terminate("Desktop notifications disabled for this session.")
        if not backend_available():
            return _terminate(
                "Cannot enable notifications: no desktop notification backend is available."
            )
        _write_state(state_path, {"enabled": True})
        return _terminate("Desktop notifications enabled for this session.")

    if payload.get("hookEventName") != "Stop":
        return {}
    if not _is_top_level(payload):
        return {}

    conv_id = str(payload["conversationId"])
    state_path = session_state(conv_id)
    state = _read_state(state_path)
    if state is None:
        return {}

    termination_reason = str(payload.get("terminationReason") or "").strip()
    if termination_reason == "TERMINAL_CUSTOM_HOOK":
        return {}

    # Wait until all background commands, subagents, and asynchronous tasks have settled.
    if payload.get("fullyIdle") is not True:
        return {}

    latest_step, latest_response_id, latest_response_text = _read_transcript_summary(
        payload.get("transcriptPath")
    )
    settlement_key: str | None = None
    if latest_response_id:
        settlement_key = f"resp:{latest_response_id}:{termination_reason}"
    elif latest_step is not None:
        settlement_key = f"step:{latest_step}:{termination_reason}:{payload.get('executionNum', 0)}"

    if settlement_key is not None and state.get("lastNotifiedKey") == settlement_key:
        return {}

    error_text = str(payload.get("error") or "").strip()
    title = f"Antigravity: {_session_title(payload, conv_id)}"
    body = _format_body(termination_reason, error_text, latest_response_text)

    if settlement_key is not None:
        try:
            _write_state(state_path, {"enabled": True, "lastNotifiedKey": settlement_key})
        except OSError:
            pass

    send_notification(title, body)
    return {}


def main() -> int:
    payload: Any = {}
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        output = handle(payload)
    except Exception as exc:
        if isinstance(payload, dict) and parse_command(payload) is not None:
            output = _terminate(f"Desktop notification command failed: {exc}")
        else:
            # A notification failure must never block or continue the turn.
            print(f"Desktop notification failed: {exc}", file=sys.stderr)
            output = {}
    print(json.dumps(output, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
