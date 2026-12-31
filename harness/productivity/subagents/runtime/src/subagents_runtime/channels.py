"""Provider-independent local channels. Cursors are per-channel, never consumed."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3

from subagents_runtime.storage import state_dir


class Denied(Exception):
    """Deliberately indistinguishable unknown, mismatched and already claimed access."""


class InvalidPosition(Exception):
    pass


class InvalidReceipt(Exception):
    pass


class InvalidStateRoot(Exception):
    pass


def _root():
    configured = os.environ.get("HARNESS_STATE_DIR")
    if configured and not Path(configured).expanduser().is_absolute():
        raise InvalidStateRoot
    root = (state_dir() / "channels").resolve()
    if any((p / ".git").exists() for p in (root, *root.parents)):
        raise InvalidStateRoot
    return root


def _digest(value):
    return hashlib.sha256(value.encode("ascii")).digest()


def _reference(kind, channel):
    return f"{kind}.{channel}.{secrets.token_urlsafe(32)}"


def _scope(reference, kind):
    match = re.fullmatch(rf"{kind}\.([0-9a-f]{{32}})\.[A-Za-z0-9_-]{{43}}", reference)
    if not match:
        raise Denied
    return match[1]


@contextmanager
def database(*, create=False):
    root = _root()
    path = root / "history.sqlite3"
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not path.is_file():
        raise Denied
    mode = "rwc" if create else "rw"
    db = sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=15, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db, *, write=False):
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _retain(result, name):
    if name is None:
        return result
    # Optional bootstrap backup, never a lookup key. No CLI command reads or
    # lists receipts. Write before commit so losing stdout doesn't burn a claim.
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
        raise InvalidReceipt
    directory = _root() / "receipts"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f"channel-{name}.json"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(result, file)
        file.flush()
        os.fsync(file.fileno())
    return {k: v for k, v in result.items() if k != "participant"} | {"receipt": str(path)}


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS channels (
            id TEXT PRIMARY KEY, invitation BLOB UNIQUE, parent BLOB NOT NULL, child BLOB)""")
    db.execute("""CREATE TABLE IF NOT EXISTS messages (
            channel TEXT REFERENCES channels(id), position INTEGER NOT NULL,
            sender TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(channel, position)) WITHOUT ROWID""")


def invite(brief, *, save_as=None):
    channel = secrets.token_hex(16)
    invitation = _reference("hci1", channel)
    participant = _reference("hcp1", channel)
    with database(create=True) as db, transaction(db, write=True):
        schema(db)
        db.execute("INSERT INTO channels VALUES (?,?,?,NULL)",
                   (channel, _digest(invitation), _digest(participant)))
        db.execute("INSERT INTO messages VALUES (?,1,'parent',?)", (channel, brief))
        result = _retain({"channel": channel, "participant": participant, "invitation": invitation}, save_as)
    return result


def claim(invitation, *, save_as=None):
    channel = _scope(invitation, "hci1")
    participant = _reference("hcp1", channel)
    with database() as db, transaction(db, write=True):
        changed = db.execute("""UPDATE channels SET child=?, invitation=NULL
            WHERE id=? AND invitation=? AND child IS NULL""",
            (_digest(participant), channel, _digest(invitation))).rowcount
        if changed != 1:
            raise Denied
        result = _retain({"channel": channel, "participant": participant}, save_as)
    return result


def _authorize(db, channel, participant):
    if _scope(participant, "hcp1") != channel:
        raise Denied
    digest = _digest(participant)
    row = db.execute("""SELECT CASE WHEN parent=? THEN 'parent' ELSE 'child' END
        FROM channels WHERE id=? AND (parent=? OR child=?)""",
        (digest, channel, digest, digest)).fetchone()
    if not row:
        raise Denied
    return row[0]


def _last(db, channel):
    return db.execute("SELECT MAX(position) FROM messages WHERE channel=?", (channel,)).fetchone()[0]


def send(channel, participant, body):
    with database() as db, transaction(db, write=True):
        sender = _authorize(db, channel, participant)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='workers'").fetchone() and db.execute(
                "SELECT 1 FROM workers WHERE channel=?", (channel,)).fetchone():
            # Only an explicit worker follow schedules a continuation.
            raise Denied
        position = _last(db, channel) + 1
        db.execute("INSERT INTO messages VALUES (?,?,?,?)", (channel, position, sender, body))
    # A send position is not a read cursor: earlier incoming messages may still be unread.
    return {"channel": channel, "position": position}


def snapshot(db, channel, participant, after, *, incoming=False):
    with transaction(db):
        sender = _authorize(db, channel, participant)
        last = _last(db, channel)
        if not 0 <= after <= last:
            raise InvalidPosition
        query = "SELECT position,sender,body FROM messages WHERE channel=? AND position>?"
        params = [channel, after]
        if incoming:
            query += " AND sender<>?"
            params.append(sender)
        rows = db.execute(query + " ORDER BY position", params)
        messages = [{"position": p, "sender": s, "body": b} for p, s, b in rows]
    return {"channel": channel, "messages": messages, "next_position": last}
