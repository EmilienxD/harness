"""One detached owner per busy period. No daemon, activity replay or disk-output parsing."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time

from . import channels as ch, workers
from .worker_providers import command, Refused, Stream
from .worker_acp import Acp
from .worker_process import Family
from .worker_pi import PiRpc

EOF = object()


def stderr_code(pipe, evidence):
    """Keep only fixed actionable categories, never persist raw native diagnostics."""
    for data in iter(lambda: pipe.readline(4096), b""):
        line = data.lower()
        for reason, markers in (
            (
                "provider_auth_required",
                (
                    b"not logged in",
                    b"authentication required",
                    b"missing environment variable",
                    b"unauthorized",
                    b"invalid api key",
                ),
            ),
            (
                "provider_quota",
                (b"quota exceeded", b"rate limit", b"429 too many requests"),
            ),
            (
                "provider_trust_required",
                (b"not a trusted", b"untrusted project", b"trust is required"),
            ),
            (
                "provider_permission_denied",
                (b"permission denied", b"approval required"),
            ),
            ("model_not_available", (b"unknown model", b"model does not exist")),
            (
                "resume_state_missing",
                (
                    b"no session found",
                    b"session not found",
                    b"conversation not found",
                    b"no conversation found",
                ),
            ),
        ):
            if any(marker in line for marker in markers):
                evidence.add(reason)


def pump(pipe, out):
    try:
        for line in iter(lambda: pipe.readline(4 * 1024 * 1024 + 1), b""):
            if len(line) > 4 * 1024 * 1024:
                raise ValueError
            out.put(json.loads(line))
    except (ValueError, OSError):
        out.put(False)
    finally:
        out.put(EOF)


def feed(pipe, data):
    try:
        with pipe:
            pipe.write(data)
    except OSError:
        pass


def turn(db, channel, seq, config, native, inputs, grant):
    argv, expected = command(config, channel, native)
    stream = Stream(config["provider"], expected)
    env = workers.child_env()
    for key, value in config.get("profile", {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    env["HARNESS_WORKER_SCOPE"] = channel
    if grant:
        env["HARNESS_WORKER_NEST"] = grant
    # Prompts never enter argv; a single native turn covers a fixed ordered prefix.
    body = (
        inputs[0][1]
        if len(inputs) == 1
        else "\n\n".join(f"[Input {pos}]\n{text}" for pos, text in inputs)
    )
    # Serialize the brief spawn boundary with cancel. No provider is running
    # during adapter preflight, and a queued stop must not launch one.
    family = None
    try:
        with ch.transaction(db, write=True):
            if not db.execute(
                "SELECT 1 FROM workers WHERE channel=? AND owner=? AND state='starting' AND cancelling=0",
                (channel, os.getpid()),
            ).fetchone():
                raise Refused("cancelled")
            family = Family(argv, config["root"], env)
            db.execute("UPDATE workers SET state='running' WHERE channel=?", (channel,))
            db.execute(
                "UPDATE worker_runs SET state='running' WHERE channel=? AND seq=?",
                (channel, seq),
            )
    except BaseException:
        if family is not None:
            family.close()
        raise
    proc = family.proc
    out = queue.Queue(maxsize=32)
    evidence = set()
    errors = threading.Thread(
        target=stderr_code, args=(proc.stderr, evidence), daemon=True
    )
    errors.start()
    threading.Thread(target=pump, args=(proc.stdout, out), daemon=True).start()
    duplex = config["provider"] in ("agy", "pi")
    if duplex:

        def send(frame):
            proc.stdin.write(json.dumps(frame).encode("utf-8") + b"\n")
            proc.stdin.flush()

        stream = (
            Acp(config, native, body, send)
            if config["provider"] == "agy"
            else PiRpc(config, expected, native, body, send)
        )
    else:
        threading.Thread(
            target=feed, args=(proc.stdin, body.encode("utf-8")), daemon=True
        ).start()
    last, eof = 0, False
    try:
        if duplex:
            stream.start()
        while not eof or proc.poll() is None:
            now = time.monotonic()
            if now - last >= 0.15:
                with ch.transaction(db, write=True):
                    row = db.execute(
                        "SELECT cancelling,state FROM workers WHERE channel=?",
                        (channel,),
                    ).fetchone()
                    if row[0] or row[1] != "running":
                        raise Refused("cancelled")
                    db.execute(
                        "UPDATE worker_runs SET progress=? WHERE channel=? AND seq=?",
                        (stream.events, channel, seq),
                    )
                last = now
            if eof:
                time.sleep(0.05)
                continue
            try:
                event = out.get(timeout=0.1)
            except queue.Empty:
                continue
            if event is EOF:
                eof = True
            else:
                stream.observe(event)
                if (
                    duplex
                    and stream.done
                    and getattr(stream, "accepted", True)
                    and not proc.stdin.closed
                ):
                    proc.stdin.close()
        errors.join(timeout=0.5)
        try:
            sid, answer = stream.finish(proc.wait(), resume=native is not None)
        except Refused as exc:
            if evidence and str(exc) in (
                "provider_failed",
                "continuation_failed",
                "incomplete_terminal_stream",
            ):
                raise Refused(sorted(evidence)[0]) from None
            raise
        return sid, answer, stream.events
    finally:
        family.close()


def main():
    (channel,) = sys.argv[1:]
    nonce = sys.stdin.buffer.readline(64).decode("ascii").strip()
    with ch.database() as db:
        # A Windows venv launcher can spawn the interpreter in a second process.
        # Exchange the bootstrap handle for the actual host's birth identity
        # under the original one-time start reservation, before any provider I/O.
        with ch.transaction(db, write=True):
            birth = workers.birth_identity(os.getpid())
            if (
                not birth
                or not db.execute(
                    """UPDATE workers SET owner=?,birth=?
                    WHERE channel=? AND nonce=? AND state='starting'""",
                    (os.getpid(), birth, channel, nonce),
                ).rowcount
            ):
                return
        while True:
            with ch.transaction(db, write=True):
                task = workers.take(db, channel, nonce)
            if task is None:
                return
            seq, config, native, inputs, grant = task
            try:
                sid, answer, n = turn(db, channel, seq, config, native, inputs, grant)
                result = dict(native=sid, answer=answer)
            except (
                Refused,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                subprocess.TimeoutExpired,
            ) as exc:
                result = dict(
                    error=str(exc)
                    if isinstance(exc, Refused)
                    else "provider_io_or_protocol_error"
                )
                if isinstance(exc, subprocess.TimeoutExpired):
                    result = dict(error="process_family_uncertain")
                n = db.execute(
                    "SELECT progress FROM worker_runs WHERE channel=? AND seq=?",
                    (channel, seq),
                ).fetchone()[0]
            with ch.transaction(db, write=True):
                if not workers.settle(
                    db, channel, nonce, seq, inputs[-1][0], n, **result
                ):
                    return
