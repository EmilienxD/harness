#!/usr/bin/env python3
"""Antigravity PreToolUse adapter reusing the shared command-guard policy core.

Antigravity user/workspace hooks fail open on non-zero exit codes, missing
binaries, timeouts, or invalid JSON responses. Every evaluable internal or
policy error therefore exits 0 with an explicit native deny response.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import command_guard_hook as core


def _deny(reason: str) -> dict[str, str]:
    return {"decision": "deny", "reason": reason}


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
    # Antigravity runs project hooks with cwd set to the .agents/ directory.
    if current.name == ".agents":
        return current.parent
    return current


def evaluate(payload: Any) -> dict[str, str]:
    """Translate an Antigravity PreToolUse payload into a native hook response."""
    if not isinstance(payload, dict):
        return _deny("Command guard could not check this action (ValueError): hook input must be a JSON object")

    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return _deny("Command guard could not check this action (ValueError): shell action must contain toolCall")

    args = tool_call.get("args")
    if not isinstance(args, dict):
        return _deny("Command guard could not check this action (ValueError): shell action must contain toolCall.args")

    command = args.get("CommandLine")
    if not isinstance(command, str) or not command.strip():
        return _deny("Command guard could not check this action (ValueError): shell action must contain a non-empty CommandLine")

    try:
        root = _resolve_root(payload)
    except (OSError, UnicodeError, ValueError):
        return _deny(core.MALFORMED_POLICY_MESSAGE)

    reason = core.denial_reason(command, root)
    if reason:
        return _deny(reason)
    # Empty JSON object passes evaluation through to normal permission checks
    # without auto-approving the command.
    return {}


def main() -> int:
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        response = evaluate(payload)
    except Exception as error:
        response = _deny(f"Command guard could not check this action ({type(error).__name__}): {error}")
    print(json.dumps(response, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
