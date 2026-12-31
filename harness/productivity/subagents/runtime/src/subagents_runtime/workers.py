"""Transactional control plane for explicitly requested, short-lived native workers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

from . import channels as ch
from .processes import birth_identity, process_alive
from .worker_providers import Refused


def schema(db):
    ch.schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS workers (
      channel TEXT PRIMARY KEY REFERENCES channels(id), config TEXT NOT NULL, state TEXT NOT NULL,
      owner INTEGER, birth TEXT, nonce TEXT, native TEXT, covered INTEGER NOT NULL DEFAULT 0,
      cancelling INTEGER NOT NULL DEFAULT 0, parent_channel TEXT REFERENCES workers(channel),
      nested_hash BLOB, nested_spent INTEGER NOT NULL DEFAULT 0, reason TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS worker_runs (
      channel TEXT NOT NULL REFERENCES workers(channel), seq INTEGER NOT NULL, first INTEGER NOT NULL,
      through INTEGER NOT NULL, state TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
      result INTEGER, reason TEXT, PRIMARY KEY(channel,seq))""")


def endpoint(receipt):
    # A path is a private capability; never enumerate or follow arbitrary paths.
    path = Path(receipt)
    if (
        not path.is_absolute()
        or path.is_symlink()
        or path.resolve().parent != ch._root() / "receipts"
        or not re.fullmatch(r"channel-worker-[a-f0-9]{32}\.json", path.name)
    ):
        raise ch.Denied
    try:
        cap = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(cap.get("channel"), str) or not re.fullmatch(
            "[a-f0-9]{32}", cap["channel"]
        ):
            raise ch.Denied
        return cap
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ch.Denied from None


def auth(db, channel, receipt):
    try:
        cap = endpoint(receipt)
        if (
            cap["channel"] != channel
            or ch._authorize(db, channel, cap["participant"]) != "parent"
        ):
            raise ch.Denied
    except (OSError, ValueError, TypeError, KeyError):
        raise ch.Denied from None
    if not db.execute("SELECT 1 FROM workers WHERE channel=?", (channel,)).fetchone():
        raise ch.Denied


def owner_live(pid, birth):
    return pid and birth and process_alive(pid) and birth_identity(pid) == birth


def reconcile(db, channel):
    state, pid, birth = db.execute(
        "SELECT state,owner,birth FROM workers WHERE channel=?", (channel,)
    ).fetchone()
    if state in ("starting", "running") and not owner_live(pid, birth):
        db.execute(
            "UPDATE workers SET state='uncertain',reason='supervisor_identity_lost' WHERE channel=?",
            (channel,),
        )
        db.execute(
            """UPDATE worker_runs SET state='uncertain',reason='supervisor_identity_lost'
                      WHERE channel=? AND state IN ('starting','running')""",
            (channel,),
        )
        state = "uncertain"
    return state


def child_env():
    # Keep native sandbox/approval/auth settings; never export parent endpoint
    # credentials, legacy hook correlation IDs or nesting grants to a child.
    return {
        k: v
        for k, v in os.environ.items()
        if not (
            k.upper().startswith("HARNESS_") and k.upper() not in ("HARNESS_STATE_DIR",)
        )
    }


def schedule(db, channel):
    nonce = secrets.token_hex(16)
    src = str(Path(__file__).resolve().parents[1])
    script = "import sys;sys.path.insert(0,sys.argv.pop(1));from subagents_runtime.worker_host import main;main()"
    proc = subprocess.Popen(
        [sys.executable, "-I", "-c", script, src, channel],
        cwd=ch._root(),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=child_env(),
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    birth = birth_identity(proc.pid)
    with proc.stdin:
        proc.stdin.write(nonce.encode("ascii") + b"\n")
    if not birth:
        proc.kill()
        proc.wait()
        raise Refused("supervisor_identity_unavailable")
    db.execute(
        """UPDATE workers SET state='starting',owner=?,birth=?,nonce=?,reason=NULL WHERE channel=?""",
        (proc.pid, birth, nonce, channel),
    )


def authorize_nested(db, config):
    parent = os.environ.get("HARNESS_WORKER_SCOPE")
    if parent is None:
        return None
    grant = os.environ.get("HARNESS_WORKER_NEST", "")
    if not re.fullmatch("[a-f0-9]{64}", grant):
        raise ch.Denied
    row = db.execute(
        """SELECT config FROM workers WHERE channel=? AND nested_hash=? AND state='running'
                        AND cancelling=0""",
        (parent, ch._digest(grant)),
    ).fetchone()
    if not row:
        raise ch.Denied
    pc = json.loads(row[0])
    if (
        pc["root"] != config["root"]
        or pc["allow_child"] != config["provider"]
        or config["allow_child"]
    ):
        raise ch.Denied
    return parent


def start(config, body, *, receipt_label=None):
    channel = secrets.token_hex(16)
    token = ch._reference("hcp1", channel)
    with ch.database(create=True) as db, ch.transaction(db, write=True):
        schema(db)
        parent = authorize_nested(db, config)
        if parent:
            db.execute(
                "UPDATE workers SET nested_hash=NULL,nested_spent=1 WHERE channel=?",
                (parent,),
            )
        db.execute(
            "INSERT INTO channels VALUES (?,NULL,?,NULL)", (channel, ch._digest(token))
        )
        db.execute("INSERT INTO messages VALUES (?,1,'parent',?)", (channel, body))
        db.execute(
            "INSERT INTO workers(channel,config,state,parent_channel) VALUES (?,?,'new',?)",
            (channel, json.dumps(config), parent),
        )
        result = ch._retain(
            {"channel": channel, "participant": token},
            receipt_label or "worker-" + secrets.token_hex(16),
        )
        schedule(db, channel)
    return {**result, "position": 1, "state": "starting"}


def follow(channel, receipt, body):
    with ch.database() as db, ch.transaction(db, write=True):
        auth(db, channel, receipt)
        state = reconcile(db, channel)
        if (
            state not in ("starting", "running", "settled")
            or db.execute(
                "SELECT cancelling FROM workers WHERE channel=?", (channel,)
            ).fetchone()[0]
        ):
            raise Refused("worker_not_continuable")
        position = ch._last(db, channel) + 1
        db.execute(
            "INSERT INTO messages VALUES (?,?,'parent',?)", (channel, position, body)
        )
        if state == "settled":
            schedule(db, channel)
    return {"channel": channel, "position": position, "state": "queued"}


def status(channel, receipt, *, position=None, cancel=False):
    with ch.database() as db, ch.transaction(db, write=True):
        auth(db, channel, receipt)
        state = reconcile(db, channel)
        if cancel and state in ("starting", "running", "settled"):
            db.execute("UPDATE workers SET cancelling=1 WHERE channel=?", (channel,))
            if state == "settled":
                db.execute(
                    "UPDATE workers SET state='cancelled' WHERE channel=?", (channel,)
                )
                state = "cancelled"
        native, covered, cancelling, reason = db.execute(
            "SELECT native,covered,cancelling,reason FROM workers WHERE channel=?",
            (channel,),
        ).fetchone()
        last = db.execute(
            "SELECT MAX(position) FROM messages WHERE channel=? AND sender='parent'",
            (channel,),
        ).fetchone()[0]
        if (
            position is not None
            and not db.execute(
                "SELECT 1 FROM messages WHERE channel=? AND position=? AND sender='parent'",
                (channel, position),
            ).fetchone()
        ):
            raise Refused("unknown_input_position")
        runs = [
            dict(
                zip(
                    (
                        "run",
                        "first",
                        "through",
                        "state",
                        "events",
                        "result_position",
                        "reason",
                    ),
                    row,
                )
            )
            for row in db.execute(
                """SELECT seq,first,through,state,progress,result,reason FROM worker_runs
                                         WHERE channel=? ORDER BY seq""",
                (channel,),
            )
        ]
        active_through = max((r["through"] for r in runs), default=0)
        queued = db.execute(
            "SELECT COUNT(*) FROM messages WHERE channel=? AND sender='parent' AND position>?",
            (channel, active_through),
        ).fetchone()[0]
        data = {
            "channel": channel,
            "state": "cancelling"
            if cancelling and state in ("starting", "running")
            else state,
            "covered": covered,
            "latest_input": last,
            "queued": queued,
            "runs": runs,
            "reason": reason,
            "native_bound": native is not None,
        }
        if position is not None:
            run = next(
                (r for r in runs if r["first"] <= position <= r["through"]), None
            )
            if run and run["state"] == "settled":
                answer = db.execute(
                    "SELECT body FROM messages WHERE channel=? AND position=?",
                    (channel, run["result_position"]),
                ).fetchone()[0]
                data["result"] = {
                    "run": run["run"],
                    "through": run["through"],
                    "answer": answer,
                }
        return data


def take(db, channel, nonce):
    """Claim the entire pending prefix, or relinquish ownership in the same writer transaction."""
    row = db.execute(
        """SELECT config,native,covered,cancelling,nested_spent FROM workers
                        WHERE channel=? AND nonce=? AND owner=? AND state IN ('starting','running')""",
        (channel, nonce, os.getpid()),
    ).fetchone()
    if not row:
        return None
    config, native, covered, cancelled, nested_spent = row
    inputs = db.execute(
        """SELECT position,body FROM messages WHERE channel=? AND sender='parent'
                        AND position>? ORDER BY position""",
        (channel, covered),
    ).fetchall()
    if cancelled or not inputs:
        db.execute(
            "UPDATE workers SET state=?,nonce=NULL,nested_hash=NULL WHERE channel=?",
            ("cancelled" if cancelled else "settled", channel),
        )
        return None
    seq = db.execute(
        "SELECT COALESCE(MAX(seq),0)+1 FROM worker_runs WHERE channel=?", (channel,)
    ).fetchone()[0]
    db.execute(
        "INSERT INTO worker_runs(channel,seq,first,through,state) VALUES (?,?,?,?,'starting')",
        (channel, seq, inputs[0][0], inputs[-1][0]),
    )
    config = json.loads(config)
    grant = (
        secrets.token_hex(32) if config["allow_child"] and not nested_spent else None
    )
    db.execute(
        "UPDATE workers SET state='starting',nested_hash=? WHERE channel=?",
        (ch._digest(grant) if grant else None, channel),
    )
    return seq, config, native, inputs, grant


def settle(
    db, channel, nonce, seq, through, events, *, native=None, answer=None, error=None
):
    row = db.execute(
        "SELECT cancelling FROM workers WHERE channel=? AND nonce=? AND state IN ('starting','running')",
        (channel, nonce),
    ).fetchone()
    if not row:
        return False
    state = (
        "uncertain"
        if error == "process_family_uncertain"
        else "cancelled"
        if row[0]
        else "failed"
        if error
        else "settled"
    )
    result = None
    if state == "settled":
        result = ch._last(db, channel) + 1
        db.execute(
            "INSERT INTO messages VALUES (?,?,'child',?)", (channel, result, answer)
        )
        db.execute(
            "UPDATE workers SET native=?,covered=?,nested_hash=NULL WHERE channel=?",
            (native, through, channel),
        )
    else:
        db.execute(
            "UPDATE workers SET state=?,reason=?,nonce=NULL,nested_hash=NULL WHERE channel=?",
            (state, error, channel),
        )
    db.execute(
        "UPDATE worker_runs SET state=?,progress=?,result=?,reason=? WHERE channel=? AND seq=?",
        (state, events, result, error, channel, seq),
    )
    return state == "settled"
