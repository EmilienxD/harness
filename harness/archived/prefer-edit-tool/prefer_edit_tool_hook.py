#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys

WORD = (
    r"(?:^|[;&|(`\n{]|\b(?:do|then|else|xargs|exec|time|nohup|env)\b)"
    r"\s*(?:sudo\s+)?"
)

PYTHON_CMD = re.compile(r"\b(?:python[0-9.]*|ipython|pypy[0-9.]*|uvx?)\b")
NODE_CMD = re.compile(r"\b(?:node|nodejs|bun|deno|npx|tsx|ts-node|esr)\b")

RULES = [
    (
        "in-place stream edit (sed -i / perl -i)",
        re.compile(WORD + r"(?:sed|perl|ruby)\b(?=[^;&|`\n]*(?:\s-[A-Za-z]*i\b|\s--in-place))"),
        None,
    ),
    (
        "awk -i inplace",
        re.compile(WORD + r"(?:g?awk)\b(?=[^;&|`\n]*inplace)"),
        None,
    ),
    (
        "tee",
        re.compile(WORD + r"tee\b"),
        None,
    ),
    (
        "inline Python writing a file",
        re.compile(
            r"open\s*\([^)]*['\"][rwaxbt+]*[wax+][rwaxbt+]*['\"]"
            r"|\.write(?:lines)?\s*\("
            r"|\.write_(?:text|bytes)\s*\("
            r"|(?:json|yaml|toml|pickle|csv)\.dump\w*\s*\("
            r"|fileinput\.input\s*\([^)]*inplace"
            r"|\.truncate\s*\("
            r"|os\.(?:replace|rename|remove|unlink|makedirs|mkdir)\s*\("
            r"|shutil\.(?:copy\w*|move|rmtree)\s*\("
        ),
        PYTHON_CMD,
    ),
    (
        "inline Node writing a file",
        re.compile(
            r"\bfsp?\w*\.(?:promises\.)?(?:writeFile|appendFile|createWriteStream|copyFile"
            r"|rename|truncate|mkdir|rm|rmdir|unlink|outputFile|writeJson\w*)\w*\s*\("
            r"|\b(?:writeFile|appendFile|createWriteStream|copyFile|truncate|unlink|outputFile)"
            r"(?:Sync)?\s*\("
            r"|\bfsp?\w*\.open\w*\s*\([^)]*['\"][rwax+]"
            r"|\.write\s*\("
            r"|\bBun\.write\s*\("
            r"|\bDeno\.(?:writeTextFile|writeFile|create|truncate|rename|remove|copyFile)\w*\s*\("
        ),
        NODE_CMD,
    ),
    (
        "PowerShell file write",
        re.compile(
            r"\b(?:Set-Content|Add-Content|Out-File|Export-Csv|Export-Clixml|Set-Item)\b"
            r"|\bNew-Item\b(?=[^;|\n]*(?:-Value\b|-ItemType\s+File\b))"
            r"|\[(?:System\.)?IO\.File\]::(?:Write|Append|Create|Delete|Move)\w*",
            re.IGNORECASE,
        ),
        None,
    ),
    (
        "patch application",
        re.compile(WORD + r"patch\b|\bgit\s+apply\b"),
        None,
    ),
    (
        "dd/truncate",
        re.compile(WORD + r"(?:dd\b(?=[^;&|`\n]*\bof=)|truncate\b)"),
        None,
    ),
]

REDIRECT = re.compile(
    r"(?:^|(?<=\s))>>?\s*(?![&>|])(?P<target>\"[^\"]*\"|'[^']*'|[^\s;&|)`<>]+)"
)
NULL_SINKS = {"nul", "null", "$null", "con", "out-null", "-"}
WORD_CHAR = re.compile(r"\w")
NUMERIC = re.compile(r"^[\d.]+$")

REMINDER = (
    "That Bash/PowerShell command wrote to a file ({signals}). In Claude Code, "
    "the Write and Edit tools are the supported path for creating and modifying "
    "files: the interface renders their result as a reviewable diff, Edit fails "
    "loudly when its target string is missing or ambiguous, and the session's "
    "read tracking stays accurate. A shell write bypasses all of that -- the diff "
    "never appears in the transcript, and a quoting, escaping, or heredoc mistake "
    "silently produces the wrong bytes with a successful exit code. Write replaces "
    "a whole file; Edit changes part of one. Shelling out is worth it only when "
    "neither fits, such as capturing the output of a command that generates the "
    "file, and re-reading the file afterwards is how that gets verified."
)


def redirect_targets(command: str) -> list[str]:
    out: list[str] = []
    for match in REDIRECT.finditer(command):
        target = match.group("target").strip("\"'")
        low = target.lower()
        if not target or low in NULL_SINKS or low.startswith("/dev/"):
            continue
        if NUMERIC.match(target) or not WORD_CHAR.search(target):
            continue
        out.append(target)
    return out


def detect(command: str) -> list[str]:
    signals: list[str] = []
    targets = redirect_targets(command)
    if targets:
        head = targets[0]
        signals.append(f"redirect to {head[:60]}")

    for label, pattern, gate in RULES:
        if label in signals or not pattern.search(command):
            continue
        if gate is not None and not gate.search(command):
            continue
        signals.append(label)
    return signals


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

    signals = detect(command)
    if not signals:
        return 0

    event = data.get("hook_event_name")
    if event not in ("PostToolUse", "PostToolUseFailure"):
        event = "PostToolUse"

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": REMINDER.format(signals="; ".join(signals)),
        }
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
