"""Explicit inspection and snapshot of the old session ledger; never open a provider."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from .storage import state_dir


def register(commands):
    group = commands.add_parser(
        "legacy",
        help="inspect or privately export the old session database without replay",
    )
    sub = group.add_subparsers(dest="operation", required=True)
    sub.add_parser(
        "inspect", help="only counts, no IDs or message bodies"
    ).set_defaults(func=run)
    export = sub.add_parser(
        "export",
        help="write a new private SQLite snapshot (may contain sensitive text)",
    )
    export.add_argument("--output", required=True, type=Path)
    export.set_defaults(func=run)


def run(args):
    source = state_dir() / "sessions.sqlite3"
    if not source.is_file():
        raise ValueError(
            "No legacy session database at this state root; nothing created."
        )
    try:
        # storage.connect() also migrates legacy schemas and reconciles inboxes.
        # This command must do neither, including against a future schema.
        with contextlib.closing(
            sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("PRAGMA query_only=ON")
            if args.operation == "inspect":
                db.execute("BEGIN")
                counts = {
                    table: db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
                    for table in ("sessions", "requests", "executions")
                }
                counts["by_request_state"] = dict(
                    db.execute("SELECT state, COUNT(*) FROM requests GROUP BY state")
                )
                print(
                    json.dumps(
                        {
                            "schema": db.execute("PRAGMA user_version").fetchone()[0],
                            **counts,
                        }
                    )
                )
                return 0
            destination = args.output.expanduser().absolute()
            if any(
                (parent / ".git").exists() for parent in destination.resolve().parents
            ):
                raise ValueError(
                    "Choose a private export directory outside version-controlled projects."
                )
            if destination.exists() or destination.is_symlink():
                raise ValueError(
                    "Export requires a new file; existing files are never replaced."
                )
            # Work alongside the requested file. Publish only a completed database,
            # without a race that could replace another export. Exclusive private temp.
            fd, tmp = tempfile.mkstemp(
                prefix=".harness-legacy-", dir=destination.parent
            )
            os.close(fd)
            try:
                with contextlib.closing(sqlite3.connect(tmp)) as copy:
                    db.backup(copy)
                    if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise ValueError(
                            "Legacy snapshot did not pass SQLite's consistency check."
                        )
                    copy.execute("PRAGMA journal_mode=DELETE")
                os.link(tmp, destination)
            finally:
                Path(tmp).unlink(missing_ok=True)
        print(
            "Exported the session database only; keep it private. Inbox files and provider conversations remain in place."
        )
        return 0
    except (sqlite3.Error, OSError) as exc:
        raise ValueError(f"Cannot inspect or export legacy state: {exc}") from exc
