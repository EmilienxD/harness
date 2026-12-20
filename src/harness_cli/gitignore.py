
from __future__ import annotations

from collections.abc import Iterable

BEGIN = "# >>> harness:{name} >>>"
END = "# <<< harness:{name} <<<"


def _fence(name: str) -> tuple[str, str]:
    return BEGIN.format(name=name), END.format(name=name)


def _join(lines: list[str]) -> str:
    return "\n".join(lines) + "\n" if lines else ""


def existing_patterns(text: str) -> set[str]:
    return {
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def block_patterns(text: str, name: str) -> list[str]:
    begin, end = _fence(name)
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == begin), None)
    if start is None:
        return []
    stop = next((i for i in range(start + 1, len(lines)) if lines[i].strip() == end), None)
    if stop is None:
        return []
    return [
        line.strip()
        for line in lines[start + 1 : stop]
        if line.strip() and not line.strip().startswith("#")
    ]


def strip_block(text: str, name: str) -> str:
    begin, end = _fence(name)
    lines = text.splitlines()

    start = next((i for i, line in enumerate(lines) if line.strip() == begin), None)
    if start is None:
        return text

    stop = next((i for i in range(start + 1, len(lines)) if lines[i].strip() == end), None)
    if stop is None:
        del lines[start]
    else:
        del lines[start : stop + 1]

    if start > 0 and not lines[start - 1].strip():
        del lines[start - 1]

    return _join(lines)


def apply(text: str, name: str, patterns: Iterable[str]) -> str:
    base = strip_block(text, name)
    already = existing_patterns(base)
    wanted = [p for p in patterns if p not in already]
    if not wanted:
        return base

    begin, end = _fence(name)
    lines = base.splitlines()
    if lines and lines[-1].strip():
        lines.append("")
    return _join([*lines, begin, *wanted, end])


def remove(text: str, name: str) -> str:
    return strip_block(text, name)
