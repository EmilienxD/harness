"""Public worker controls, real OS lifecycles; this synthetic CLI is not native-provider evidence."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

SRC = Path(__file__).resolve().parents[2] / "harness/productivity/subagents/runtime/src"
sys.path.insert(0, str(SRC))
from subagents_runtime.worker_providers import Refused, Stream
from subagents_runtime.worker_acp import Acp
from subagents_runtime.processes import process_alive


@pytest.fixture
def fixture(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bin = tmp_path / "bin"
    bin.mkdir()
    js = bin / "fake.js"
    js.write_text(
        r"""const fs=require('fs'), cp=require('child_process'), path=require('path');
const args=process.argv.slice(2), cwd=process.cwd();
(async()=>{
const input=fs.readFileSync(0,'utf8'), sid="aabbccdd-1234-4567-89ab-000000000001";
const send=(d)=>console.log(JSON.stringify(d));
if(args.includes('resume') && !args.includes(sid))process.exit(8);
send({type:'thread.started',thread_id:sid});
if(input==='slow'){
 const g=cp.spawn(process.execPath,['-e',"setTimeout(()=>require('fs').writeFileSync('escaped','bad'),3000)"],{stdio:'ignore'});
 fs.writeFileSync('pids',JSON.stringify([process.pid,g.pid]));
 await new Promise(r=>setTimeout(r,20000));
}
const fd=fs.openSync('exclusive','wx');
try{
 fs.appendFileSync('executions',JSON.stringify({input,mode:args.includes('resume')?'resume':'start'})+'\n');
 if(input==='hold')while(!fs.existsSync('release'))await new Promise(r=>setTimeout(r,15));
 if(input==='bad'){send({type:'error',message:'fixture-secret-never-print'});process.exitCode=9;return}
 send({type:'item.completed',item:{type:'agent_message',text:'final-'+fs.readFileSync('executions','utf8').trim().split('\n').length}});
 send({type:'turn.completed'});
}finally{fs.closeSync(fd);fs.unlinkSync('exclusive')}
})().catch(()=>process.exit(7));
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        # Windows npm's cmd shape: product resolves directly to Node, not cmd.exe.
        (bin / "codex.cmd").write_text(
            '@echo off\n& "%_prog%" "%dp0%\\fake.js" %*\n', encoding="utf-8"
        )
    else:
        f = bin / "codex"
        f.write_text("#!/usr/bin/env node\n" + js.read_text())
        f.chmod(0o700)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in ("PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "TEMP", "TMP")
    }
    home = tmp_path / "home"
    home.mkdir()
    env.update(
        PATH=str(bin) + os.pathsep + env.get("PATH", ""),
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home),
        LOCALAPPDATA=str(home),
        HARNESS_STATE_DIR=str(tmp_path / "state"),
        PYTHONPATH=str(SRC),
    )

    def call(*args, body="", code=0, extra=None):
        p = subprocess.run(
            [sys.executable, "-m", "subagents_runtime.cli", "worker", *map(str, args)],
            cwd=project,
            env={**env, **(extra or {})},
            input=body,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert p.returncode == code, (p.stdout, p.stderr)
        assert "fixture-secret-never-print" not in p.stderr + p.stdout
        return json.loads(p.stdout or p.stderr.splitlines()[-1])

    def start(body):
        d = call("start", "--provider", "codex", "--root", project, body=body)
        return d["channel"], d["receipt"]

    return project, call, start, env


def until(fn):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        val = fn()
        if val:
            return val
        time.sleep(0.025)
    pytest.fail("fixture checkpoint not reached")


def test_busy_race_order_recovery_and_stale_wait(fixture):
    project, call, start, _ = fixture
    endpoint = start("hold")
    until(lambda: (project / "executions").exists())
    assert call("recover", endpoint[1])["channel"] == endpoint[0]
    assert (
        call("wait", *endpoint, "--position", 1, "--timeout", 0, code=4)["state"]
        == "running"
    )
    with ThreadPoolExecutor(max_workers=4) as exe:
        pending = [
            (s, exe.submit(call, "follow", *endpoint, body=s))
            for s in ("red", "green", "blue")
        ]
        inputs = [(p.result()["position"], s) for s, p in pending]
        assert call("status", *endpoint)["queued"] == 3
        race = exe.submit(call, "follow", *endpoint, body="boundary")
        (project / "release").touch()
        inputs.append((race.result()["position"], "boundary"))
    s = call("wait", *endpoint, "--position", max(inputs)[0], "--timeout", 10)
    assert s["result"]["answer"] != "final-1"
    assert call("result", *endpoint, "--position", 1)["result"]["answer"] == "final-1"
    runs = [
        json.loads(line) for line in (project / "executions").read_text().splitlines()
    ]
    assert [r["mode"] for r in runs] == ["start"] + ["resume"] * (len(runs) - 1)
    assert len(runs) in (2, 3) and len(runs) == len(s["runs"])
    assert [
        msg
        for r in runs[1:]
        for msg in r["input"].splitlines()
        if msg and not msg.startswith("[Input ")
    ] == [v for _, v in sorted(inputs)]
    assert (
        call(
            "wait-all", "--target", *endpoint, 1, "--target", *endpoint, max(inputs)[0]
        )[1]["result"]
        == s["result"]
    )
    other = start("other")
    assert call("status", endpoint[0], other[1], code=3)["error"] == "denied"
    assert call("wait", *other, "--position", 1)["result"]["run"] == 1


def test_cancel_native_shim_and_grandchild(fixture):
    project, call, start, _ = fixture
    endpoint = start("slow")
    until(lambda: (project / "pids").is_file())
    pids = json.loads((project / "pids").read_text())
    assert all(process_alive(p) for p in pids)
    call("cancel", *endpoint)
    final = call("wait", *endpoint, "--position", 1, "--timeout", 8, code=1)
    assert final["state"] == "cancelled" and "result" not in final
    until(lambda: not any(process_alive(p) for p in pids))
    time.sleep(3.1)
    assert not (project / "escaped").exists()
    assert (
        call("follow", *endpoint, body="new", code=2)["error"]
        == "worker_not_continuable"
    )


def test_failed_partial_never_publishes_or_exposes_error(fixture):
    _, call, start, _ = fixture
    end = start("bad")
    out = call("wait", *end, "--position", 1, "--timeout", 10, code=1)
    assert (
        out["state"] == "failed"
        and out["reason"] == "provider_failed"
        and "result" not in out
    )
    assert call("result", *end, "--position", 1, code=1)["covered"] == 0


def test_uncertain_supervisor_never_relaunches(fixture):
    import sqlite3

    project, call, start, env = fixture
    end = start("hold")
    until(lambda: (project / "executions").exists())
    with sqlite3.connect(
        Path(env["HARNESS_STATE_DIR"]) / "channels/history.sqlite3"
    ) as db:
        db.execute(
            "UPDATE workers SET birth='not-the-known-process' WHERE channel=?", end[:1]
        )
    assert call("status", *end)["state"] == "uncertain"
    assert (
        call("follow", *end, body="replay", code=2)["error"] == "worker_not_continuable"
    )
    (project / "release").touch()
    assert call("recover", end[1])["state"] == "uncertain"
    assert len((project / "executions").read_text().splitlines()) == 1


def test_invalid_selections_and_nested_scope(fixture):
    project, call, _, _ = fixture
    for args, reason in [
        (["--root", project / "absent"], "invalid_root"),
        (["--root", project, "--model", "--fixture-secret-never-print=value"], "usage"),
        (["--root", project, "--skill", "absent"], "requested_skill_not_verifiable"),
    ]:
        assert (
            call("start", "--provider", "codex", *args, body="a", code=2)["error"]
            == reason
        )
    assert (
        call("start", "--provider", "claude", "--root", project, body="x", code=2)[
            "error"
        ]
        == "already_trusted_root_confirmation_required"
    )
    cap = {"HARNESS_WORKER_SCOPE": "0" * 32, "HARNESS_WORKER_NEST": "a" * 64}
    assert (
        call(
            "start",
            "--provider",
            "codex",
            "--root",
            project,
            body="x",
            extra=cap,
            code=3,
        )["error"]
        == "denied"
    )


@pytest.mark.parametrize(
    "provider,sequence",
    [
        (
            "claude",
            [
                {"type": "system", "subtype": "init", "session_id": "ID"},
                {
                    "type": "result",
                    "session_id": "ID",
                    "subtype": "success",
                    "is_error": False,
                    "result": "quota",
                    "permission_denials": [{}],
                },
            ],
        ),
        (
            "codex",
            [
                {"type": "thread.started", "thread_id": "ID"},
                {
                    "type": "item.completed",
                    "item": {
                        "type": "agent_message",
                        "phase": "commentary",
                        "text": "partial",
                    },
                },
                {"type": "turn.completed"},
            ],
        ),
        (
            "pi",
            [
                {"type": "session", "id": "ID"},
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "quota"}],
                        "stopReason": "error",
                    },
                },
                {"type": "agent_settled"},
            ],
        ),
    ],
)
def test_failure_never_answer(provider, sequence):
    sid = "aaabbbcc-2222-4333-8444-555555555555"
    stream = Stream(provider, sid)
    for event in sequence:
        stream.observe(json.loads(json.dumps(event).replace('"ID"', json.dumps(sid))))
    with pytest.raises(Refused):
        stream.finish(0)


def test_acp_identity_correlation_readonly_and_terminal():
    frames = []
    sid = "aaabbbcc-2222-4333-8444-555555555555"

    def build(native=None):
        d = Acp({"root": "/fixture"}, native, "input", frames.append)
        d.start()
        d.observe(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "protocolVersion": 1,
                    "agentCapabilities": {"loadSession": True},
                },
            }
        )
        return d

    for native in (None, sid):
        d = build(native)
        assert frames[-1]["method"] == ("session/load" if native else "session/new")
        d.observe({"jsonrpc": "2.0", "id": 2, "result": {"sessionId": sid}})
        d.observe(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": sid,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "finished"},
                    },
                },
            }
        )
        d.observe({"jsonrpc": "2.0", "id": 3, "result": {"stopReason": "end_turn"}})
        assert d.finish(0) == (sid, "finished")
    for method in (
        "fs/read_text_file",
        "fs/write_text_file",
        "terminal/create",
        "session/request_permission",
    ):
        d = build()
        with pytest.raises(Refused, match="denied"):
            d.observe({"jsonrpc": "2.0", "id": 7, "method": method})
    d = build(sid)
    with pytest.raises(Refused, match="resume_rejected"):
        d.observe({"jsonrpc": "2.0", "id": 2, "error": {"code": -32000}})


def test_missing_executable_and_defaults_do_not_mutate_configuration(fixture):
    project, call, _, _ = fixture
    config = project / ".harness" / "config.json"
    config.parent.mkdir()
    initial = json.dumps(
        {
            "version": 1,
            "providers": {
                "chatgpt": {
                    "delegations": {
                        "general": {
                            "model": "fixture/noncatalog-model",
                            "effort": "high",
                        }
                    }
                }
            },
        }
    ).encode()
    config.write_bytes(initial)
    endpoint = call(
        "start",
        "--provider",
        "chatgpt",
        "--root",
        project,
        body="bounded",
        extra={"PATH": str(project / "no-binaries")},
    )
    state = call(
        "wait",
        endpoint["channel"],
        endpoint["receipt"],
        "--position",
        1,
        "--timeout",
        8,
        code=1,
    )
    assert state["reason"] == "executable_missing" and "result" not in state
    assert config.read_bytes() == initial


def test_acp_only_picks_announced_model_and_effort():
    sid = "aaabbbcc-2222-4333-8444-555555555555"
    frames = []
    a = Acp(
        {"root": "/fixture", "model": "X", "effort": "high"},
        None,
        "task",
        frames.append,
    )
    a.start()
    a.observe(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": 1,
                "agentCapabilities": {"loadSession": True},
            },
        }
    )
    options = [
        {
            "id": "model",
            "type": "select",
            "category": "model",
            "currentValue": "Y",
            "options": [{"value": "X"}],
        },
        {
            "id": "reasoning",
            "type": "select",
            "category": "thought_level",
            "currentValue": "high",
            "options": [{"value": "high"}],
        },
    ]
    a.observe(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"sessionId": sid, "configOptions": options},
        }
    )
    assert (
        frames[-1]["method"] == "session/set_config_option"
        and frames[-1]["params"]["value"] == "X"
    )
    with pytest.raises(Refused, match="not_confirmed"):
        a.observe({"jsonrpc": "2.0", "id": 3, "result": {"configOptions": options}})
