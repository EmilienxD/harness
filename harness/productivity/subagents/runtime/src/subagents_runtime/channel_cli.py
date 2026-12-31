"""The persistent runtime's explicit, scriptable channel interface."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import time

from subagents_runtime import channels


def _error(code, message, status):
    print(json.dumps({"error": code, "message": message}), file=sys.stderr)
    return status


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default echoes invalid arguments (possibly a copied credential).
        raise SystemExit(_error("usage", "Invalid channel arguments; see harness channel --help.", 2))


def register(commands):
    group = commands.add_parser("channel", help="pair two independent local participants")
    actions = group.add_subparsers(dest="action", required=True)
    for name, description in (
        ("invite", "create a channel with an initial brief"),
        ("connect", "claim the single-use invitation read from stdin"),
        ("send", "append a message"),
        ("read", "return ordered history after a position"),
        ("wait", "wait for incoming messages after a position"),
    ):
        parser = actions.add_parser(name, help=description, description=description)
        if name in {"invite", "connect"}:
            parser.add_argument("--save-as", help="retain credentials in a new private local receipt instead of stdout")
        if name in {"send", "read", "wait"}:
            parser.add_argument("channel", help="public channel ID; set HARNESS_CHANNEL_PARTICIPANT privately")
        if name in {"invite", "send"}:
            parser.add_argument("--file", type=Path, help="read the exact UTF-8 bytes from this file instead of stdin")
        if name in {"read", "wait"}:
            parser.add_argument("--after", type=int, default=0, help="last processed position (default: 0)")
        if name == "wait":
            parser.add_argument("--timeout", type=float, help="seconds to wait; omit to wait until interrupted")
        parser.set_defaults(func=run)


def _body(path):
    raw = sys.stdin.buffer.read() if path is None else path.read_bytes()
    return raw.decode("utf-8")


def run(args):
    try:
        if args.action == "invite":
            result = channels.invite(_body(args.file), save_as=args.save_as)
        elif args.action == "connect":
            invitation = sys.stdin.buffer.readline(256).decode("ascii").rstrip("\r\n")
            result = channels.claim(invitation, save_as=args.save_as)
        else:
            credential = os.environ.get("HARNESS_CHANNEL_PARTICIPANT", "")
            if args.action == "send":
                result = channels.send(args.channel, credential, _body(args.file))
            else:
                wait = args.action == "wait"
                timeout = args.timeout if wait else None
                if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
                    return _error("usage", "Timeout must be finite and nonnegative.", 2)
                deadline = None if timeout is None else time.monotonic() + timeout
                with channels.database() as db:
                    while True:
                        result = channels.snapshot(db, args.channel, credential, args.after, incoming=wait)
                        if not wait or result["messages"]:
                            break
                        remaining = None if deadline is None else deadline - time.monotonic()
                        if remaining is not None and remaining <= 0:
                            print(json.dumps({**result, "status": "timeout"}))
                            return 4
                        time.sleep(0.2 if remaining is None else min(0.2, remaining))
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except channels.Denied:
        return _error("denied", "Invalid invitation or participant for this channel.", 3)
    except channels.InvalidPosition:
        return _error("position", "Position is outside this channel's history.", 2)
    except channels.InvalidReceipt:
        return _error("usage", "Use a 1–64 character receipt label: letters, digits, hyphens or underscores; start with a letter or digit.", 2)
    except channels.InvalidStateRoot:
        return _error("state_root", "Use an absolute local state directory outside repositories.", 2)
    except FileExistsError:
        return _error("receipt_exists", "Choose a new receipt label; the existing receipt was not replaced.", 2)
    except (OSError, UnicodeError, sqlite3.Error):
        # Never include paths, raw stdin or credentials in diagnostics.
        return _error("io", "Cannot read the input, write the output, or access local channel storage.", 1)
    except KeyboardInterrupt:
        return _error("cancelled", "Interrupted.", 130)
