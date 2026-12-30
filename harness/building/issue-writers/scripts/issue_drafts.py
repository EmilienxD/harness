#!/usr/bin/env python3
"""Agent-facing CLI for portable Markdown issue draft batches and GitHub publication."""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
if (_SCRIPT_DIR / "issues_core.py").is_file():
    sys.path.insert(0, str(_SCRIPT_DIR))
else:
    sys.path.insert(0, str(_SCRIPT_DIR.parent))

import issues_core  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    return issues_core.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
