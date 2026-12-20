#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys

SHELL_READ_COMMANDS = re.compile(r"(^|[;&|(`\n]+)\s*(cat|sed|awk|gawk|head|tail|nl)\b")

POWERSHELL_READ_COMMANDS = re.compile(
    r"(^|[;&|(`\n]+)\s*(Get-Content|gc|cat|type|Select-String|sls)\b"
    r"|\[(?:System\.)?IO\.File\]::Read\w*",
    re.IGNORECASE,
)

REMINDER = (
    "This command used a shell file-read command (cat/sed/awk/head/tail/nl or "
    "PowerShell's Get-Content/Select-String family). For reading file contents, "
    "prefer the built-in Read tool instead of shelling out -- it's faster, "
    "avoids shell-quoting/escaping issues, and has built-in support for line "
    "ranges and large files."
)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if not isinstance(data, dict):
        return 0

    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    command = tool_input.get("command")
    if not isinstance(command, str) or not command:
        return 0

    if SHELL_READ_COMMANDS.search(command) or POWERSHELL_READ_COMMANDS.search(command):
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": REMINDER,
            }
        }))

    return 0


if __name__ == "__main__":
    sys.exit(main())
