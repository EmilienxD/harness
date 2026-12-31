"""Receipt-scoped, explicit controls; only start and follow may launch processes."""

import json
import math
import os
import secrets
from pathlib import Path
import sqlite3
import sys
import time

from . import channels as ch, workers
from .channel_cli import _body, _error
from .worker_providers import NAMES, Refused, settings


def register(commands):
    group = commands.add_parser("worker", help="explicit headless worker control")
    subs = group.add_subparsers(dest="action", required=True)
    for name in (
        "start",
        "follow",
        "status",
        "result",
        "wait",
        "wait-all",
        "cancel",
        "recover",
    ):
        p = subs.add_parser(name)
        p.set_defaults(func=run)
        if name == "start":
            p.add_argument("--provider", choices=NAMES, required=True)
            p.add_argument("--root", type=Path, required=True)
            p.add_argument("--model")
            p.add_argument("--effort")
            p.add_argument("--skill")
            p.add_argument(
                "--already-trusted-root",
                action="store_true",
                help="confirm the developer already trusts this exact local directory",
            )
            p.add_argument(
                "--allow-child",
                choices=NAMES,
                help="explicitly authorize one level of same-root delegation to this provider",
            )
        elif name == "wait-all":
            p.add_argument(
                "--target",
                nargs=3,
                metavar=("CHANNEL", "RECEIPT", "POSITION"),
                action="append",
                required=True,
            )
        elif name == "recover":
            p.add_argument("receipt", type=Path)
        else:
            p.add_argument("channel")
            p.add_argument("receipt", type=Path)
        if name in ("start", "follow"):
            p.add_argument("--file", type=Path)
        if name in ("wait", "result"):
            p.add_argument("--position", type=int, required=True)
        if name in ("wait", "wait-all"):
            p.add_argument("--timeout", type=float, default=30)


def wait(targets, timeout):
    if not math.isfinite(timeout) or timeout < 0:
        raise Refused("invalid_timeout")
    deadline = time.monotonic() + timeout
    while True:
        snapshots = [workers.status(c, r, position=int(p)) for c, r, p in targets]
        settled = all(
            "result" in s or s["state"] in ("failed", "cancelled", "uncertain")
            for s in snapshots
        )
        if settled or time.monotonic() >= deadline:
            return snapshots, (
                0 if all("result" in s for s in snapshots) else 1 if settled else 4
            )
        time.sleep(min(0.15, max(0, deadline - time.monotonic())))


def run(a):
    try:
        code = 0
        if a.action == "start" and os.environ.get("HARNESS_WORKER_SCOPE") is not None:
            # Authorize a nested destination before reading its configuration or
            # an input file. Recheck transactionally when recording the launch.
            with ch.database() as db, ch.transaction(db):
                workers.authorize_nested(
                    db,
                    {
                        "provider": NAMES[a.provider],
                        "root": str(a.root.resolve()),
                        "allow_child": a.allow_child,
                    },
                )
            if a.file and not a.file.resolve().is_relative_to(a.root.resolve()):
                raise ch.Denied
        if a.action in ("start", "follow"):
            body = _body(a.file)
            if not body.strip():
                raise Refused("empty_input")
            if a.action == "start":
                config = settings(
                    a.provider,
                    a.root,
                    a.model,
                    a.effort,
                    a.skill,
                    a.already_trusted_root,
                    a.allow_child,
                )
                label = "worker-" + secrets.token_hex(16)
                path = ch._root() / "receipts" / f"channel-{label}.json"
                print(
                    f"Private local recovery receipt: {path}",
                    file=sys.stderr,
                    flush=True,
                )
                data = workers.start(config, body, receipt_label=label)
            else:
                data = workers.follow(a.channel, a.receipt, body)
        elif a.action in ("wait", "wait-all"):
            targets = (
                a.target
                if a.action == "wait-all"
                else [(a.channel, a.receipt, a.position)]
            )
            data, code = wait(targets, a.timeout)
            if a.action == "wait":
                data = data[0]
        elif a.action == "recover":
            channel = workers.endpoint(a.receipt)["channel"]
            data = {**workers.status(channel, a.receipt), "receipt": str(a.receipt)}
        else:
            data = workers.status(
                a.channel,
                a.receipt,
                position=getattr(a, "position", None),
                cancel=a.action == "cancel",
            )
            if a.action == "result" and "result" not in data:
                code = 1 if data["state"] in ("failed", "cancelled", "uncertain") else 4
        print(json.dumps(data, ensure_ascii=True))
        return code
    except ch.Denied:
        return _error("denied", "Invalid worker endpoint or delegation scope.", 3)
    except Refused as e:
        return _error(str(e), "Worker request refused.", 2)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        sqlite3.Error,
        ch.InvalidStateRoot,
    ):
        return _error(
            "io_or_usage", "Check local state, input, and worker arguments.", 2
        )
    except KeyboardInterrupt:
        return _error("interrupted", "Wait interrupted; work is not cancelled.", 130)
