import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

STAGED = Path(__file__).resolve().parents[2] / "harness/productivity/subagents/staged"


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    explicit = os.environ.get("HARNESS_CHANNEL_TEST_BINARY")
    if explicit:
        return Path(explicit).resolve(strict=True)
    env = tmp_path_factory.mktemp("preview-runtime")
    subprocess.run(["uv", "venv", str(env)], check=True)
    bindir = env / ("Scripts" if os.name == "nt" else "bin")
    subprocess.run(["uv", "pip", "install", "--python", str(bindir / ("python.exe" if os.name == "nt" else "python")), str(STAGED.parent / "runtime")], check=True)
    return bindir / ("harness.exe" if os.name == "nt" else "harness")


def test_nested_routes_recovery_and_mismatches(runtime, tmp_path):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "ComSpec") if k in os.environ}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path), HARNESS_STATE_DIR=str(tmp_path / "state"))
    parties = [tmp_path / name for name in ("parent A", "child B", "child C")]
    for party, provider in zip(parties, ("chatgpt", "pi", "antigravity"), strict=True):
        subprocess.run([sys.executable, STAGED / "stage.py", "--skills-root", party / "skills", "--runtime",
                        runtime, "--provider", provider], check=True, env=env)
        assert sorted(f.name for f in (party / "skills").iterdir()) == ["connect-agent", "reply-to-agent", "subagents-toolkit"]
        assert (party / "skills/connect-agent/agents/openai.yaml").exists() == (provider == "chatgpt")

    def call(party, skill, action, *argv, data="", status=0, state=None):
        proc = subprocess.run([sys.executable, f"skills/{skill}/scripts/partner.py", action, *argv],
                              cwd=parties[party], env={**env, **({"HARNESS_STATE_DIR": str(state)} if state else {})},
                              input=data.encode(), capture_output=True, timeout=15)
        assert proc.returncode == status
        assert b"hcp1." not in proc.stdout + proc.stderr
        assert b"hci1." not in proc.stderr
        if status != 0:
            assert not proc.stdout
            return {}
        return json.loads(proc.stdout)

    tool, connect, reply = "subagents-toolkit", "connect-agent", "reply-to-agent"
    parent = call(0, tool, "invite", data="brief B")
    pair = lambda x: (x["channel"], x["receipt"])
    call(0, tool, "send", *pair(parent), data="update before claim")
    call(1, connect, "connect", data=parent["invitation"], state=tmp_path / "other-state", status=3)
    child = call(1, connect, "connect", data=parent["invitation"])
    call(1, connect, "connect", data=parent["invitation"], status=3)
    assert [m["body"] for m in child["messages"]] == ["brief B", "update before claim"]
    second = call(0, tool, "invite", data="different A -> C")
    call(2, connect, "connect", data=second["invitation"])
    nested = call(1, tool, "invite", data="different B -> C")
    leaf = call(2, connect, "connect", data=nested["invitation"])
    call(1, tool, "send", *pair(nested), data="private to leaf")
    call(2, reply, "send", *pair(leaf), data="private to B")
    call(1, reply, "send", *pair(child), data="to A only")
    call(1, reply, "send", nested["channel"], child["receipt"], data="wrong destination", status=1)
    call(1, reply, "send", child["channel"], Path(child["receipt"]).name, data="guessed filename", status=1)
    call(0, reply, "send", child["channel"], child["channel"], data="public id only", status=1)
    forged = Path(child["receipt"]).with_name("channel-child-" + "0" * 32 + ".json")
    forged.write_text(json.dumps({"channel": child["channel"], "participant": "not-a-credential"}))
    call(1, connect, "recover", forged, status=3)
    restored = call(1, connect, "recover", child["receipt"])
    assert [m["body"] for m in restored["messages"]] == ["brief B", "update before claim", "to A only"]
    assert "invitation" not in restored and restored["channel"] == child["channel"]
    assert call(0, tool, "read", *pair(parent))["messages"] == restored["messages"]
    assert [m["body"] for m in call(0, tool, "read", *pair(second))["messages"]] == ["different A -> C"]
    assert [m["body"] for m in call(1, tool, "read", *pair(nested))["messages"]] == [
        "different B -> C", "private to leaf", "private to B"]
    with subprocess.Popen([sys.executable, "skills/subagents-toolkit/scripts/partner.py", "wait",
                           *pair(parent), "--after", "3", "--timeout", "0.5"],
                          cwd=parties[0], env=env, stdout=subprocess.PIPE) as waiter:
        import time
        time.sleep(0.25)
        assert waiter.poll() is None
        waiter.terminate()
        waiter.communicate(timeout=10)
    call(0, tool, "send", *pair(parent), data="follow-up after cancelled wait")
    assert [m["body"] for m in call(1, connect, "recover", child["receipt"])["messages"]][3:] == [
        "follow-up after cancelled wait"]


def test_stage_script_supports_grok_provider(runtime, tmp_path):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "ComSpec") if k in os.environ}
    skills = tmp_path / "grok-skills"
    subprocess.run(
        [sys.executable, STAGED / "stage.py", "--skills-root", skills, "--runtime", runtime, "--provider", "grok"],
        check=True,
        env=env,
    )
    assert sorted(f.name for f in skills.iterdir()) == ["connect-agent", "reply-to-agent", "subagents-toolkit"]
    assert not (skills / "connect-agent/agents/openai.yaml").exists()
