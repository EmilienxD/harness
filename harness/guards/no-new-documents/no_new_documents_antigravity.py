#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

import no_new_documents_hook as core


COMMAND = re.compile(r"[ \t]*/(approve|reject)-doc-draft(?:[ \t]+([^\r\n]*))?[ \t]*")
LIMIT = 256 * 1024
TOOLS = frozenset({"write_file", "edit_file", "run_command"})


def _root(payload: dict[str, Any]) -> Path:
    workspaces = payload.get("workspacePaths", [])
    if not isinstance(workspaces, list) or len(workspaces) > 1:
        raise ValueError("a single project workspace is required")
    if workspaces:
        value = workspaces[0]
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError("workspace path must be absolute")
        return Path(value).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and Path(cwd).is_absolute():
        return Path(cwd).resolve()
    raise ValueError("project workspace is missing")


def _deny(reason: str) -> dict:
    return {"decision": "deny", "reason": reason}


def _stop(message: str) -> dict:
    return {"injectSteps": [{"errorMessage": {"userMessage": message}}], "terminationBehavior": "terminate"}


def _guard(payload: dict) -> dict:
    call = payload.get("toolCall")
    if not isinstance(call, dict) or not isinstance(call.get("name"), str):
        raise ValueError("toolCall with name is required")
    name = call["name"]
    if name not in TOOLS:
        return {}
    args = call.get("args")
    if not isinstance(args, dict):
        raise ValueError("toolCall.args must be an object")
    root = _root(payload)
    tool_cwd = root
    if name == "run_command":
        command = args.get("CommandLine")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("shell command must contain CommandLine")
        if "Cwd" in args:
            cwd = args["Cwd"]
            if not isinstance(cwd, str) or not cwd.strip():
                raise ValueError("invalid shell Cwd")
            tool_cwd = (root / cwd).resolve()
        candidates = core._shell_candidates(command, tool_cwd)
    else:
        path = args.get("Path")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("file action must contain Path")
        candidates = [path]
    patterns = core._configuration(root)
    if os.name == "nt":
        patterns = tuple(tuple(re.compile(pattern.pattern, re.IGNORECASE) for pattern in group) for group in patterns)
    target = core.new_document([str(tool_cwd / path) for path in candidates], root, patterns, strict_paths=True)
    return _deny(core.draft_guidance(target, root, core.ANTIGRAVITY, tool_cwd=tool_cwd)) if target else {}


def _submission(payload: dict, prompt: str) -> int | None:
    value = payload.get("transcriptPath")
    if not isinstance(value, str) or not Path(value).is_absolute():
        return None
    path = Path(value)
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        stream.seek(max(0, end - LIMIT))
        if end > LIMIT:
            stream.readline()
        lines = stream.read(LIMIT).rstrip().splitlines()
    if not lines:
        return None
    record = json.loads(lines[-1])
    if not isinstance(record, dict) or record.get("type") != "USER_INPUT":
        return None
    source = record.get("source", "USER")
    content = record.get("content")
    if source not in {"USER", "USER_EXPLICIT"} or not isinstance(content, str):
        return None
    if content != prompt:
        request, end, _ = content.partition("</USER_REQUEST>")
        if (source != "USER_EXPLICIT" or not end or not request.startswith("<USER_REQUEST>")
                or request.removeprefix("<USER_REQUEST>").strip() != prompt.strip()):
            return None
    step = record.get("step_index")
    return step if type(step) is int and 0 <= step < 2**63 else None


def _prompt(payload: dict) -> dict:
    session = payload.get("conversationId")
    if (type(payload.get("invocationNum")) is not int or payload["invocationNum"] != 0
            or not isinstance(session, str) or not session or payload.get("rootConversationId", session) != session):
        return {}
    prompt = payload.get("lastUserInput")
    if not isinstance(prompt, str):
        return {}
    match = COMMAND.fullmatch(prompt)
    try:
        step = _submission(payload, prompt)
    except (OSError, ValueError, UnicodeError):
        step = None
    if step is None:
        return _stop("Could not verify an explicit user draft command; no draft was changed.") if match else {}
    root = _root(payload)
    state = core._notice_path(root, session).parent
    state.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{root}\0{session}".encode()).hexdigest()
    with closing(sqlite3.connect(state / "antigravity.sqlite3", timeout=3)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS cursor (session TEXT PRIMARY KEY, step INTEGER NOT NULL)")
        claimed = db.execute(
            "INSERT INTO cursor VALUES (?, ?) ON CONFLICT(session) DO UPDATE SET step=excluded.step "
            "WHERE excluded.step > cursor.step", (key, step)
        ).rowcount == 1
    if not claimed:
        return _stop("This draft command was already handled.") if match else {}
    notices = core._notice_path(root, session)
    if match:
        message, outcomes = core.draft_command(root, match[1], match[2] or "")
        if outcomes:
            try:
                core._record_outcomes(notices, outcomes)
            except OSError:
                message += "\nThe agent could not be told about this; mention it in your next message."
        return _stop(message)
    context = "\n".join(part for part in (core._flush_notice(notices), core._pending_notice(root)) if part)
    return {"injectSteps": [{"systemMessage": {"systemMessage": context}}]} if context else {}


def evaluate(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("hook input must be an object")
    event = payload.get("hookEventName")
    if event == "PreToolUse":
        return _guard(payload)
    if event == "PreInvocation":
        return _prompt(payload)
    return {}


def main() -> int:
    payload = {}
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        result = evaluate(payload)
    except Exception as error:
        message = f"Document guard could not check this action ({type(error).__name__}): {error}"
        result = _stop(message) if isinstance(payload, dict) and payload.get("hookEventName") == "PreInvocation" else _deny(message)
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
