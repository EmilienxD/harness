#!/usr/bin/env python3
"""Antigravity PreToolUse/PostToolUse adapter reusing prefer-fewer-comments core.

Captures pre-mutation file snapshots on PreToolUse keyed by (conversationId,
toolCall.id), pops and compares against disk contents on successful PostToolUse,
and appends forward-looking budget guidance via `overwriteResult` while
preserving the original tool output. Never blocks tool execution.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import prefer_fewer_comments_hook as core


SUPPORTED_TOOLS = frozenset({"write_file", "edit_file"})
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
SNAPSHOT_TTL_SECONDS = 3600
OVERWRITE_LIMIT = 8000


def _state_dir() -> Path:
    configured = os.environ.get("HARNESS_PFC_STATE_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path(tempfile.gettempdir()) / "harness_pfc_antigravity"


def _resolve_root(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list):
        for entry in workspaces:
            if isinstance(entry, str) and entry.strip():
                return Path(entry).resolve()
    current = Path.cwd().resolve()
    if current.name == ".agents":
        return current.parent
    return current


def _resolve_target(raw_path: str, root: Path) -> Path:
    candidate = Path(raw_path)
    return candidate if candidate.is_absolute() else (root / candidate)


def _snapshot_path(conversation_id: str, call_id: str) -> Path:
    digest = hashlib.sha256(f"{conversation_id}\0{call_id}".encode("utf-8")).hexdigest()
    return _state_dir() / "snapshots" / f"{digest}.json"


def _prune_snapshots(directory: Path, now: float) -> None:
    try:
        for entry in directory.iterdir():
            if not entry.name.endswith(".json"):
                continue
            try:
                if now - entry.stat().st_mtime > SNAPSHOT_TTL_SECONDS:
                    entry.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError:
        pass


def _read_text_safe(path: Path) -> str | None:
    try:
        if not path.is_file():
            return ""
        if path.stat().st_size > MAX_SNAPSHOT_BYTES:
            return None
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _save_snapshot(conversation_id: str, call_id: str, target: Path, before: str, existed: bool, now: float) -> None:
    snap = _snapshot_path(conversation_id, call_id)
    _prune_snapshots(snap.parent, now)
    data = json.dumps({
        "path": str(target),
        "before": before,
        "existed": existed,
        "ts": now,
    })
    try:
        _write_atomic(snap, data)
    except OSError:
        pass


def _pop_snapshot(conversation_id: str, call_id: str) -> dict[str, Any] | None:
    if not call_id:
        return None
    snap = _snapshot_path(conversation_id, call_id)
    try:
        raw = snap.read_text(encoding="utf-8")
    except OSError:
        return None
    finally:
        try:
            snap.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _cooldown_dir(conversation_id: str) -> Path | None:
    safe = "".join(ch for ch in conversation_id if ch.isalnum() or ch in "-_")
    if not safe:
        return None
    return _state_dir() / "cooldown" / safe


def _cooldown_file(directory: Path, relative_path: str) -> Path:
    digest = hashlib.sha256(relative_path.encode("utf-8")).hexdigest()[:24]
    return directory / f"{digest}.ts"


def _is_in_cooldown(directory: Path | None, relative_path: str, now: float) -> bool:
    if directory is None:
        return False
    marker = _cooldown_file(directory, relative_path)
    try:
        stamp = float(marker.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return now - stamp < core.REMIND_INTERVAL_SECONDS


def _mark_cooldown(directory: Path | None, relative_path: str, now: float) -> bool:
    """Record cooldown timestamp and return True if this was the first delivery in the conversation."""
    if directory is None:
        return True
    delivered_marker = directory / "_delivered"
    first = not delivered_marker.is_file()
    try:
        _write_atomic(_cooldown_file(directory, relative_path), f"{now}\n")
        if first:
            _write_atomic(delivered_marker, f"{now}\n")
    except OSError:
        pass
    return first


def _fallback_added(tool_name: str, args: dict[str, Any], after: str) -> set[int]:
    """Conservative added-line estimate if a PreToolUse snapshot was unavailable."""
    lines = after.splitlines()
    if not lines:
        return set()
    if tool_name == "write_file":
        if args.get("Append"):
            content = str(args.get("Content") or "")
            count = len(content.splitlines())
            start = max(0, len(lines) - count)
            return set(range(start, len(lines)))
        return set(range(len(lines)))
    if tool_name == "edit_file":
        replacements: list[tuple[str, str]] = []
        edits = args.get("Edits")
        if isinstance(edits, list) and edits:
            for item in edits:
                if isinstance(item, dict) and isinstance(item.get("Replacement"), str):
                    replacements.append((str(item.get("Target") or ""), item["Replacement"]))
        elif isinstance(args.get("Replacement"), str):
            replacements.append((str(args.get("Target") or ""), args["Replacement"]))
        added: set[int] = set()
        for old_chunk, new_chunk in replacements:
            rel_added = core.added_indices(old_chunk, new_chunk)
            if not rel_added:
                continue
            pos = after.find(new_chunk)
            if pos >= 0:
                base_line = after[:pos].count("\n")
                added.update(base_line + idx for idx in rel_added)
        return added
    return set()


def _handle_pre(payload: dict[str, Any], now: float) -> dict[str, Any]:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {}
    tool_name = tool_call.get("name")
    if tool_name not in SUPPORTED_TOOLS:
        return {}
    call_id = str(tool_call.get("id") or "")
    args = tool_call.get("args")
    if not call_id or not isinstance(args, dict):
        return {}
    raw_path = args.get("Path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return {}
    if core.family_for(raw_path) is None:
        return {}
    root = _resolve_root(payload)
    target = _resolve_target(raw_path, root)
    existed = target.is_file()
    before = _read_text_safe(target)
    if before is None:
        return {}
    conversation_id = str(payload.get("conversationId") or "")
    _save_snapshot(conversation_id, call_id, target, before, existed, now)
    return {}


def _handle_post(payload: dict[str, Any], now: float) -> dict[str, Any]:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {}
    call_id = str(tool_call.get("id") or "")
    conversation_id = str(payload.get("conversationId") or "")
    # Always pop any captured snapshot first so failed or denied calls never leave stale state.
    snapshot = _pop_snapshot(conversation_id, call_id)

    tool_name = tool_call.get("name")
    if tool_name not in SUPPORTED_TOOLS:
        return {}

    error = payload.get("error")
    if isinstance(error, str) and error.strip():
        return {}

    args = tool_call.get("args")
    if not isinstance(args, dict):
        args = {}
    raw_path = args.get("Path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raw_path = snapshot.get("path") if isinstance(snapshot, dict) else None
    if not isinstance(raw_path, str) or not raw_path.strip():
        return {}

    family = core.family_for(raw_path)
    if family is None:
        return {}

    root = _resolve_root(payload)
    target = _resolve_target(raw_path, root)
    if not target.is_file():
        return {}
    after = _read_text_safe(target)
    if after is None:
        return {}

    relative = core.normalise(str(target), root)
    limits = dict(core.DEFAULT_LIMITS)
    patterns: list[tuple[bool, Any]] = []
    for source in core.rules_sources(root):
        overrides, source_patterns = core.parse_rules(source)
        limits.update(overrides)
        patterns.extend(source_patterns)

    if core.exempt(patterns, relative):
        return {}

    cooldown = _cooldown_dir(conversation_id)
    if _is_in_cooldown(cooldown, relative, now):
        return {}

    after_clean = after.lstrip("\ufeff")
    previous: str | None = None
    if isinstance(snapshot, dict) and isinstance(snapshot.get("before"), str):
        previous = snapshot["before"].lstrip("\ufeff")
        added = core.added_indices(previous, after_clean)
    else:
        added = _fallback_added(tool_name, args, after_clean)

    if not added:
        return {}

    items = core.findings(after_clean, added, family, limits, previous=previous)
    if not items:
        return {}

    first = _mark_cooldown(cooldown, relative, now)
    message = core.build_message([(relative, items)], limits, first)[:core.MESSAGE_LIMIT]
    original = str(payload.get("result") or "")
    advisory = f"[prefer-fewer-comments]\n{message}"
    combined = f"{original}\n\n{advisory}" if original else advisory
    return {"overwriteResult": combined[:OVERWRITE_LIMIT]}


def evaluate(payload: Any, *, now: float | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    timestamp = time.time() if now is None else now
    event = payload.get("hookEventName")
    if event == "PreToolUse":
        return _handle_pre(payload, timestamp)
    if event == "PostToolUse":
        return _handle_post(payload, timestamp)
    return {}


def main() -> int:
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        response = evaluate(payload)
    except Exception:
        response = {}
    print(json.dumps(response, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
