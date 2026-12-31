"""Independent clients, no provider/hook environment. Set HARNESS_CHANNEL_TEST_BINARY
to repeat the same acceptance scenarios against an installed persistent runtime.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

import pytest


RUNTIME = Path(__file__).resolve().parents[2] / "harness/productivity/subagents/runtime/src"


@pytest.fixture
def clients(tmp_path):
    binary = os.environ.get("HARNESS_CHANNEL_TEST_BINARY")
    # Only operating-system plumbing. Never forward provider variables, live
    # profiles, caller credentials, inherited PYTHONPATH, or a personal state dir.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "ComSpec") if k in os.environ}
    home = tmp_path / "home"
    home.mkdir()
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home),
               TMP=str(tmp_path), TEMP=str(tmp_path), HARNESS_STATE_DIR=str(tmp_path / "state"))
    if binary:
        command = [str(Path(binary).resolve())]
    else:
        command = [sys.executable, "-m", "subagents_runtime.cli"]
        env["PYTHONPATH"] = str(RUNTIME)
    folders = [tmp_path / "parent cwd", tmp_path / "child cwd"]
    for folder in folders:
        folder.mkdir()

    def start(*args, participant="", child=False, state=None):
        private = dict(env)
        if state is not None:
            private["HARNESS_STATE_DIR"] = str(state)
        if participant:
            private["HARNESS_CHANNEL_PARTICIPANT"] = participant
        return subprocess.Popen([*command, "channel", *args], env=private, cwd=folders[int(child)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def call(*args, body="", status=0, **kwargs):
        return finish(start(*args, **kwargs), body, status)

    return start, call, folders


def finish(process, body="", status=0):
    out, err = process.communicate(body.encode(), timeout=20)
    # Don't put bootstrap secrets or subprocess environment in failure diagnostics.
    assert process.returncode == status
    if status in {0, 4}:
        assert not err
        return json.loads(out)
    assert not out
    return json.loads(err)


def paired(call):
    first = call("invite", body="brief")
    other = call("connect", body=first["invitation"], child=True)
    return first["channel"], first["participant"], other["participant"]


def test_rejects_repository_and_relative_state_roots(clients):
    _, call, folders = clients
    (folders[0] / ".git").mkdir()
    for state in (folders[0] / "private", ".harness"):
        assert call("invite", "--save-as", "parent", body="must not persist",
                    state=state, status=2)["error"] == "state_root"
    assert not (folders[0] / "private").exists()
    assert not (folders[0] / ".harness").exists()


def test_preclaim_updates_single_winner_and_recovery(clients):
    start, call, folders = clients
    brief = "\ufeff# Crème fraîche 🧭\r\n\r\n~~~js\n  ` α\n~~~\r\n"
    updates = ["  leading indent\n\ntrailing blank\n\n", "a\x00b\r古い駅"]
    (folders[0] / "brief.md").write_bytes(brief.encode())
    parent = call("invite", "--file", "brief.md")
    c, p, inv = parent["channel"], parent["participant"], parent["invitation"]
    for body in updates:
        call("send", c, participant=p, body=body)
    claims = [start("connect", child=True) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda proc: proc.communicate(inv.encode(), timeout=15), claims))
    assert sorted(proc.returncode for proc in claims) == [0, 3]
    success, = [json.loads(o) for (o, _), proc in zip(results, claims) if proc.returncode == 0]
    failure, = [(o, e) for (o, e), proc in zip(results, claims) if proc.returncode]
    assert failure[0] == b"" and json.loads(failure[1])["error"] == "denied"
    assert inv.encode() not in failure[1]
    ch = success["participant"]
    assert success["channel"] == c and p != ch
    child = dict(child=True, participant=ch)
    history = call("read", c, **child)
    assert [m["body"] for m in history["messages"]] == [brief, *updates]
    assert [m["position"] for m in history["messages"]] == [1, 2, 3]
    assert history["next_position"] == 3
    assert call("wait", c, "--timeout", "0", **child) == history
    for msg in ("yes\n\n", "but note\tΔ", "ready"):
        call("send", c, body=msg, **child)
    before = call("wait", c, "--after", "3", "--timeout", "0", participant=p)
    assert [m["body"] for m in before["messages"]] == ["yes\n\n", "but note\tΔ", "ready"]
    assert all(m["sender"] == "child" for m in before["messages"])
    call("send", c, body="follow-up", participant=p)
    assert call("read", c, "--after", "7", **child)["messages"] == []
    assert call("wait", c, "--after", "3", "--timeout", "0", **child)["messages"] == [
        {"sender": "parent", "position": 7, "body": "follow-up"}]
    assert call("read", c, **child)["messages"][:3] == history["messages"]


def test_competing_appends_and_read_during_output(clients):
    start, call, _ = clients
    c, p, ch = paired(call)
    def write(i):
        call("send", c, body=str(i), participant=(p, ch)[i % 2], child=bool(i % 2))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(write, range(16)))
    history = call("read", c, participant=p)
    assert [m["position"] for m in history["messages"]] == list(range(1, 18))
    assert {(m["body"], m["sender"]) for m in history["messages"][1:]} == {
        (str(i), ("parent", "child")[i % 2]) for i in range(16)}

    # Backpressure holds the reader in stdout after its snapshot. A concurrent
    # commit belongs to the next suffix, even if the caller didn't finish reading.
    payload = "雪\n" * 100_000
    call("send", c, participant=ch, body=payload)
    read = start("read", c, "--after", "17", participant=p)
    try:
        first_byte = read.stdout.read(1)
        assert first_byte
        call("send", c, participant=ch, body="late")
        out, err = read.communicate(timeout=15)
        assert read.returncode == 0 and not err
        snap = json.loads(first_byte + out)
        assert snap["next_position"] == 18 and [m["body"] for m in snap["messages"]] == [payload]
    finally:
        if read.poll() is None:
            read.kill()
            read.communicate(timeout=15)
    assert call("read", c, "--after", "18", participant=p)["messages"] == [
        {"position": 19, "body": "late", "sender": "child"}]

    interrupted = start("read", c, "--after", "17", participant=p)
    assert interrupted.stdout.read(1)
    interrupted.stdout.close()
    interrupted.wait(timeout=15)
    assert call("read", c, "--after", "17", participant=p)["messages"][0]["body"] == payload


def test_wait_ignores_own_writes_timeout_cancel_and_retry(clients):
    start, call, _ = clients
    c, p, ch = paired(call)
    waiting = start("wait", c, "--after", "1", "--timeout", "8", participant=p)
    call("send", c, body="own", participant=p)
    timed = call("wait", c, "--after", "1", "--timeout", "0.3", participant=p, status=4)
    assert timed == {"channel": c, "status": "timeout", "messages": [], "next_position": 2}
    assert waiting.poll() is None
    call("send", c, participant=ch, body="incoming")
    assert finish(waiting)["messages"] == [{"position": 3, "sender": "child", "body": "incoming"}]
    cancelled = start("wait", c, "--after", "3", "--timeout", "3", participant=p)
    time.sleep(0.25)
    assert cancelled.poll() is None
    cancelled.kill()
    call("send", c, body="still running", participant=ch)
    cancelled.communicate(timeout=10)
    replay = call("wait", c, "--after", "3", "--timeout", "0", participant=p)
    assert replay["messages"] == [{"position": 4, "body": "still running", "sender": "child"}]


def test_retain_before_claim_even_if_output_is_lost(clients):
    start, call, folders = clients
    result = call("invite", "--save-as", "parent", body="recoverable")
    assert "participant" not in result
    receipt = Path(result["receipt"])
    assert receipt.is_relative_to(folders[0].parent / "state")
    initial = receipt.read_bytes()
    p = json.loads(initial)
    assert p["invitation"] == result["invitation"] and p["channel"] == result["channel"]
    assert call("connect", "--save-as", "parent", body=p["invitation"], status=2)["error"] == "receipt_exists"
    assert receipt.read_bytes() == initial
    assert call("connect", "--save-as", "../outside", body=p["invitation"], status=2)["error"] == "usage"

    # Closing the consumer before releasing stdin means that no bootstrap output
    # can reach it. Successful recovery does not depend on subprocess return code.
    proc = start("connect", "--save-as", "child", child=True)
    proc.stdout.close()
    proc.stdin.write(p["invitation"].encode())
    proc.stdin.close()
    proc.wait(timeout=10)
    err = proc.stderr.read()
    retained = json.loads((receipt.parent / "channel-child.json").read_bytes())
    assert retained["participant"].encode() not in err and p["invitation"].encode() not in err
    c = retained["channel"]
    assert call("connect", body=p["invitation"], status=3)["error"] == "denied"
    assert call("send", c, body="recovered", child=True, participant=retained["participant"])["position"] == 2
    assert call("read", c, participant=p["participant"])["messages"][-1]["body"] == "recovered"
    # No CLI resolution of friendly receipt labels or receipt paths.
    for guessed in ("parent", str(receipt)):
        assert call("read", c, participant=guessed, status=3)["error"] == "denied"


def test_denials_are_generic_and_do_not_mutate_or_disclose(clients):
    start, call, _ = clients
    parent = call("invite", body="private A")
    c, p, inv = parent["channel"], parent["participant"], parent["invitation"]
    other, other_parent, _ = paired(call)
    child = call("connect", body=inv)["participant"]
    denied = call("connect", body=inv, status=3)
    assert denied["error"] == "denied"
    for ref in ("", "agent-1", c, inv, other_parent,
                other_parent.replace(other, c), f"hcp1.{c}.{secrets.token_urlsafe(32)}"):
        for args in (("read", c), ("send", c), ("wait", c, "--timeout", "0")):
            assert call(*args, participant=ref, status=3, body="should not persist") == denied
    assert call("connect", body=p, status=3) == denied
    assert call("connect", body=inv.replace(c, other), status=3) == denied
    assert call("read", other, participant=child, status=3) == denied
    assert call("read", c, "--after", "2", participant=p, status=2)["error"] == "position"
    assert call("wait", c, "--timeout", "nan", participant=p, status=2)["error"] == "usage"
    for invalid in (("read", c, "--unexpected", p), ("wait", c, "--timeout", p), (p,)):
        # Unlike stock argparse diagnostics, usage failures never interpolate secrets.
        proc = start(*invalid)
        out, err = proc.communicate(timeout=15)
        assert not out and proc.returncode == 2 and p.encode() not in err
        assert json.loads(err)["error"] == "usage"
    h = call("read", c, participant=child)
    assert h["messages"] == [{"position": 1, "sender": "parent", "body": "private A"}]
