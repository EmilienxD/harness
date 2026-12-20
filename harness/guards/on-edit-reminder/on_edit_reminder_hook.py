#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

_common_source = Path(__file__).resolve().parents[2] / "internal" / "path-guard-common"
if Path(__file__).resolve().parent.parent.name == "guards" and _common_source.is_dir():
    sys.path.insert(0, str(_common_source))
import path_guard_common as common

PROVIDER = "chatgpt" if "--chatgpt" in sys.argv else "claude"

RULES_NAME = "on-edit-reminder.toml"

MESSAGE_LIMIT = 1800 if PROVIDER == "chatgpt" else 10000

MAX_LISTED = 10

REMIND_INTERVAL_SECONDS = 120



class Rule:
    __slots__ = ("negated", "pattern", "files")

    def __init__(self, negated: bool, pattern: re.Pattern[str], files: tuple[str, ...]) -> None:
        self.negated = negated
        self.pattern = pattern
        self.files = files



def compile_pattern(pattern: str) -> re.Pattern[str] | None:
    pattern = pattern.strip().strip("\r")
    if pattern.startswith("/"):
        pattern = pattern[1:]
    dir_only = pattern.endswith("/")
    pattern = pattern.rstrip("/")
    if not pattern:
        return None
    anchored = "/" in pattern

    out = []
    i, n = 0, len(pattern)
    while i < n:
        if pattern.startswith("**", i):
            full_segment = i == 0 or pattern[i - 1] == "/"
            after = pattern[i + 2:i + 3]
            if full_segment and after == "/":
                out.append("(?:[^/]+/)*")
                i += 3
            elif full_segment and i + 2 == n:
                out.append(".*")
                i += 2
            else:
                out.append("[^/]*")
                i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    body = "".join(out)
    if dir_only:
        body += "(?:/.*)?"
    if anchored:
        return re.compile("^" + body + "$")
    return re.compile("^(?:[^/]+/)*" + body + "$")


def parse_rules(path: Path) -> tuple[list[Rule], list[int]]:
    rules: list[Rule] = []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("version") != 1 or set(data) - {"version", "rules"}:
            raise ValueError
        for entry in data.get("rules", []):
            if not isinstance(entry, dict) or set(entry) - {"patterns", "require", "exclude"}:
                raise ValueError
            patterns, files = entry.get("patterns"), entry.get("require", [])
            excluded = entry.get("exclude", False)
            if (not isinstance(patterns, list) or not patterns or
                    not all(isinstance(item, str) and item for item in patterns) or
                    not isinstance(files, list) or
                    not all(isinstance(item, str) and item for item in files) or
                    not isinstance(excluded, bool) or (excluded and files) or
                    (not excluded and not files)):
                raise ValueError
            normalised = tuple(item.replace("\\", "/") for item in files)
            for pattern in patterns:
                compiled = compile_pattern(pattern)
                if compiled is None:
                    raise ValueError
                rules.append(Rule(excluded, compiled, normalised))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, ValueError, TypeError):
        return [], [1]
    return rules, []


def matching_files(rules: list[Rule], rel_path: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if not rule.pattern.match(rel_path):
            continue
        if rule.negated:
            found, seen = [], set()
        else:
            for required in rule.files:
                if required not in seen:
                    seen.add(required)
                    found.append(required)
    return found



def project_root() -> Path:
    root = os.environ.get("CLAUDE_PROJECT_DIR") if PROVIDER == "claude" else None
    return Path(root) if root else Path.cwd()


def normalise(path_text: str, root: Path) -> str | None:
    return common.relative(path_text, root)


def display_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)



def marker_path(payload: dict[str, Any]) -> Path | None:
    session_id = payload.get("session_id") or ""
    safe = "".join(c for c in session_id if c.isalnum() or c in "-_")
    if not safe:
        return None
    return Path(tempfile.gettempdir()) / f"{PROVIDER}_on_edit_reminder_{safe}.marker"


def load_reminded(marker: Path | None) -> dict[str, float]:
    if marker is None:
        return {}
    out: dict[str, float] = {}
    try:
        text = marker.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        stamp, _, key = line.partition("\t")
        if not key.strip():
            continue
        try:
            out[key.strip()] = float(stamp)
        except ValueError:
            continue
    return out


def mark_reminded(marker: Path | None, reminded: dict[str, float], keys: Iterable[str], now: float) -> None:
    if marker is None or not keys:
        return
    updated = dict(reminded)
    for key in keys:
        updated[key] = now
    try:
        marker.write_text(
            "".join(f"{stamp}\t{key}\n" for key, stamp in sorted(updated.items())),
            encoding="utf-8",
        )
    except (OSError, UnicodeError):
        pass


def due(reminded: dict[str, float], key: str, now: float, interval: float | None = REMIND_INTERVAL_SECONDS) -> bool:
    last = reminded.get(key)
    if last is None:
        return True
    return interval is not None and now - last >= interval



def emit(message: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": message,
        }
    }))


def listing(files: list[str]) -> str:
    shown = [f"`{f}`" for f in files[:MAX_LISTED]]
    extra = len(files) - len(shown)
    if extra:
        shown.append(f"{extra} more")
    if len(shown) == 1:
        return shown[0]
    return ", ".join(shown[:-1]) + " and " + shown[-1]


def build_message(rel_path: str, missing: list[str]) -> str:
    them = "it" if len(missing) == 1 else "them"
    files = listing(missing)
    return (
        f"You just edited `{rel_path}`, which `{RULES_NAME}` ties to required reading: "
        f"{files}. The edit was allowed, not checked -- nothing here says it complies.\n"
        f"Read {them} now, with the Read tool, before your next edit. Then re-check "
        f"`{rel_path}` and every other file you have changed this session against {them}, "
        f"and correct every violation you find immediately -- do not defer the corrections "
        f"to the end of the task, and do not report the work as done while one stands. "
        f"Fixing the parts that don't comply is what this reminder is for; rewriting "
        f"compliant code is not."
    )


def main() -> int:
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(event, dict):
        return 0

    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    root = project_root().resolve()
    tool_input = dict(tool_input)
    if event.get("cwd"):
        tool_input.setdefault("cwd", event["cwd"])
    event["tool_input"] = tool_input
    common.observe(event, root, PROVIDER)
    if event.get("hook_event_name") == "PostToolUse" and not common.successful(event.get("tool_response", {})):
        return 0
    paths = [common.relative(path, root) for path in common.edit_paths(event.get("tool_name"), tool_input, root)]
    paths = list(dict.fromkeys(path for path in paths if path is not None))
    if not paths:
        return 0
    rel_path = ", ".join(paths)

    sources: list[Path] = []
    seen_paths: set[Path] = set()
    for candidate in (
        Path(__file__).with_name(RULES_NAME),
        Path.home() / ".harness" / "guards" / RULES_NAME,
        root / ".harness" / "guards" / RULES_NAME,
    ):
        try:
            key = candidate.resolve()
        except OSError:
            continue
        if key in seen_paths or not candidate.is_file():
            continue
        seen_paths.add(key)
        sources.append(candidate)

    all_rules: list[Rule] = []
    diagnostics: list[tuple[str | None, str]] = []
    for source in sources:
        rules, bad_lines = parse_rules(source)
        all_rules.extend(rules)
        if bad_lines:
            shown = ", ".join(str(n) for n in bad_lines[:3])
            extra = f" (+{len(bad_lines) - 3} more)" if len(bad_lines) > 3 else ""
            diagnostics.append((
                f"badlines:{display_path(source, root)}:{shown}{extra}",
                f"`{display_path(source, root)}` line(s) {shown}{extra} don't match the "
                "the TOML rule schema and were ignored.",
            ))

    required = list(dict.fromkeys(f for path in paths for f in matching_files(all_rules, path)))

    existing: list[str] = []
    unreadable: list[str] = []
    for required_file in required:
        if (root / required_file).is_file():
            existing.append(required_file)
        else:
            unreadable.append(required_file)

    now = time.time()
    marker = marker_path(event)
    reminded = load_reminded(marker)

    fresh_unreadable = [f for f in unreadable if due(reminded, f"missing:{f}", now, None)]
    if fresh_unreadable:
        diagnostics.append((
            None,
            "Required by {0} but not readable, so {1} skipped: {2}. Fix the rules or create the file(s).".format(
                RULES_NAME,
                "it was" if len(fresh_unreadable) == 1 else "they were",
                ", ".join(f"`{f}`" for f in fresh_unreadable),
            ),
        ))

    already_read = common.confirmed_reads(event, existing, root, PROVIDER)
    missing = [f for f in existing if f not in already_read and due(reminded, f, now)]

    fresh_diagnostics = [
        (key, text) for key, text in diagnostics if key is None or due(reminded, key, now, None)
    ]

    parts = []
    if missing:
        parts.append(build_message(rel_path, missing))
    parts.extend(text for _, text in fresh_diagnostics)
    if not parts:
        return 0

    mark_reminded(
        marker,
        reminded,
        missing
        + [f"missing:{f}" for f in fresh_unreadable]
        + [key for key, _ in fresh_diagnostics if key is not None],
        now,
    )
    emit("\n".join(parts)[:MESSAGE_LIMIT])
    return 0


if __name__ == "__main__":
    sys.exit(main())
