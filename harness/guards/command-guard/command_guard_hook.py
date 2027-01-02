#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path


CONFIG_NAME = "command-guard.toml"


def _config_sources(root: Path) -> list[Path]:
    personal = Path(os.environ.get("HARNESS_PI_SUPPORT_DIR", Path(__file__).parent)) / CONFIG_NAME
    candidates = [
        personal if personal.is_file() else Path(__file__).with_name(CONFIG_NAME),
        Path.home() / ".harness" / "guards" / CONFIG_NAME,
        root / ".harness" / "guards" / CONFIG_NAME,
    ]
    sources: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        key = candidate.resolve()
        if key not in seen and candidate.is_file():
            seen.add(key)
            sources.append(candidate)
    return sources


POSIX_CLASSES = {
    "[:space:]": r"\s",
}


def _python_pattern(pattern: str) -> str:
    for posix, python in POSIX_CLASSES.items():
        pattern = pattern.replace(posix, python)
    return pattern


def _rules(root: Path) -> list[tuple[re.Pattern[str], str]]:
    rules: list[tuple[re.Pattern[str], str]] = []
    sources = _config_sources(root)
    if not sources:
        raise ValueError("command-guard configuration is missing")
    for source in sources:
        data = tomllib.loads(source.read_text(encoding="utf-8-sig"))
        if data.get("version") != 1 or set(data) != {"version", "rules"}:
            raise ValueError("invalid command-guard configuration")
        entries = data["rules"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("command-guard requires rules")
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"reason", "patterns"}:
                raise ValueError("invalid command-guard rule")
            reason, patterns = entry["reason"], entry["patterns"]
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("invalid command-guard reason")
            if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) and p for p in patterns):
                raise ValueError("invalid command-guard patterns")
            rules.extend((re.compile(_python_pattern(pattern), re.IGNORECASE), reason.strip()) for pattern in patterns)
    return rules


MALFORMED_POLICY_MESSAGE = (
    "Command blocked because the command-guard policy could not be "
    "loaded safely. Repair or restore command-guard.toml."
)


def denial_reason(command: str, root: Path) -> str | None:
    try:
        rules = _rules(root)
    except (OSError, UnicodeError, re.error, tomllib.TOMLDecodeError, ValueError, KeyError):
        return MALFORMED_POLICY_MESSAGE
    for pattern, reason in rules:
        if pattern.search(command):
            return f"Command blocked by command-guard policy: {reason}."
    return None


_UNSET = object()


def _is_cursor_schema(payload: object) -> bool:
    return isinstance(payload, dict) and (
        "cursor_version" in payload or "conversation_id" in payload
    )


def _grok_root(payload: dict) -> Path:
    for key in ("workspaceRoot", "workspace_root"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return Path(value).resolve()
    roots = payload.get("workspace_roots")
    if isinstance(roots, list):
        for entry in roots:
            if isinstance(entry, str) and entry.strip():
                return Path(entry).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    for env_key in ("GROK_WORKSPACE_ROOT", "CURSOR_PROJECT_DIR"):
        env_value = os.environ.get(env_key)
        if isinstance(env_value, str) and env_value.strip():
            return Path(env_value).resolve()
    return Path.cwd().resolve()


def _deny(reason: str, *, grok: bool = False, cursor_schema: bool = False) -> None:
    if grok:
        if cursor_schema:
            print(json.dumps({
                "permission": "deny",
                "user_message": reason,
                "agent_message": reason,
            }))
        else:
            print(json.dumps({"decision": "deny", "reason": reason}))
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


def _allow(*, grok: bool = False, cursor_schema: bool = False) -> None:
    if grok:
        print(json.dumps({"permission": "allow"} if cursor_schema else {}))


def main() -> int:
    grok = "--grok" in sys.argv[1:]
    payload: object = None
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        check_action(payload, grok=grok)
    except Exception as error:
        _deny(
            f"Command guard could not check this action ({type(error).__name__}): {error}",
            grok=grok,
            cursor_schema=_is_cursor_schema(payload),
        )
    return 0


def check_action(payload: object = _UNSET, *, grok: bool | None = None) -> None:
    if grok is None:
        grok = "--grok" in sys.argv[1:]
    if payload is _UNSET:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("hook input must be a JSON object")
    cursor_schema = _is_cursor_schema(payload)
    tool_input = payload.get("tool_input")
    if tool_input is None and grok and "toolInput" in payload:
        tool_input = payload.get("toolInput")
    if not isinstance(tool_input, dict):
        raise ValueError("shell action must contain tool_input")
    command = tool_input.get("command")
    if command is None and grok and "cmd" in tool_input:
        command = tool_input.get("cmd")
    if not isinstance(command, str) or not command:
        raise ValueError("shell action must contain a non-empty command")

    try:
        if grok:
            root = _grok_root(payload)
        else:
            configured_root = None if "--chatgpt" in sys.argv else os.environ.get("CLAUDE_PROJECT_DIR")
            root = Path(configured_root).resolve() if configured_root else Path.cwd().resolve()
    except (OSError, UnicodeError, ValueError):
        _deny(MALFORMED_POLICY_MESSAGE, grok=grok, cursor_schema=cursor_schema)
        return

    reason = denial_reason(command, root)
    if reason:
        _deny(reason, grok=grok, cursor_schema=cursor_schema)
    else:
        _allow(grok=grok, cursor_schema=cursor_schema)


if __name__ == "__main__":
    raise SystemExit(main())
