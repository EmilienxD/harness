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
from subagents_runtime.worker_providers import (
    NAMES,
    Refused,
    Stream,
    command,
    executable,
    profile_paths,
    settings,
)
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
        (
            "grok",
            [
                {"type": "available_commands", "tools": ["Shell"], "commands": []},
                {"type": "text", "data": "Attempting tool."},
                {
                    "type": "tool_call",
                    "toolCallId": "call_1",
                    "status": "pending",
                },
                {
                    "type": "tool_call_update",
                    "toolCallId": "call_1",
                    "status": "failed",
                    "rawOutput": {"rejected": True},
                },
                {"type": "text", "data": "Denied."},
                {"type": "end", "stopReason": "end_turn", "sessionId": "ID"},
            ],
        ),
        (
            "grok",
            [
                {"type": "text", "data": "partial"},
                {"type": "end", "stopReason": "max_tokens", "sessionId": "ID"},
            ],
        ),
        (
            "grok",
            [
                {"type": "error", "message": "upstream failure"},
                {"type": "text", "data": "stale"},
                {"type": "end", "stopReason": "end_turn", "sessionId": "ID"},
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


def test_grok_names_profile_paths_and_executable_fallback(tmp_path, monkeypatch):
    assert NAMES["grok"] == "grok"
    assert NAMES["cursor"] == "grok"

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("GROK_HOME", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    assert profile_paths("grok") == {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "GROK_HOME": None,
    }
    assert executable("grok") is None

    fallback_bin = home / ".grok" / "bin"
    fallback_bin.mkdir(parents=True)
    fallback_exe = fallback_bin / ("grok.cmd" if os.name == "nt" else "grok")
    fallback_exe.write_text("@echo off\n" if os.name == "nt" else "#!/bin/sh\n", encoding="utf-8")
    if os.name != "nt":
        fallback_exe.chmod(0o700)
    assert executable("grok") == str(fallback_exe.resolve())

    custom_home = tmp_path / "custom-grok"
    custom_bin = custom_home / "bin"
    custom_bin.mkdir(parents=True)
    custom_exe = custom_bin / ("grok.cmd" if os.name == "nt" else "grok")
    custom_exe.write_text("@echo off\n" if os.name == "nt" else "#!/bin/sh\n", encoding="utf-8")
    if os.name != "nt":
        custom_exe.chmod(0o700)
    monkeypatch.setenv("GROK_HOME", str(custom_home))
    assert profile_paths("grok")["GROK_HOME"] == str(custom_home)
    assert executable("grok") == str(custom_exe.resolve())


def test_grok_settings_and_command(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_grok = fake_bin / ("grok.exe" if os.name == "nt" else "grok")
    fake_grok.write_bytes(b"")
    if os.name != "nt":
        fake_grok.chmod(0o700)
    monkeypatch.setenv("PATH", str(fake_bin))
    monkeypatch.setenv("GROK_HOME", str(tmp_path / "grok-home"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    cfg_path = project / ".harness" / "config.json"
    cfg_path.parent.mkdir()
    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "providers": {
                    "grok": {
                        "delegations": {
                            "general": {
                                "model": "grok-build",
                                "effort": "high",
                                "deniedTools": ["Shell", "Delete"],
                            }
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    cfg = settings("cursor", project)
    assert cfg["provider"] == "grok"
    assert cfg["model"] == "grok-build"
    assert cfg["effort"] == "high"
    assert cfg["denied"] == ["Shell", "Delete"]
    assert cfg["profile"]["GROK_HOME"] == str(tmp_path / "grok-home")
    assert cfg["executable"] == str(fake_grok.resolve())

    argv_start, expected_start = command(cfg, "chan1", None)
    assert expected_start is None
    assert argv_start == [
        str(fake_grok.resolve()),
        "--no-leader",
        "--no-memory",
        "--no-subagents",
        "--always-approve",
        "--output-format",
        "streaming-json",
        "--cwd",
        str(project.resolve()),
        "--model",
        "grok-build",
        "--reasoning-effort",
        "high",
        "--disallowed-tools",
        "Shell,Delete",
        "-p",
    ]

    sid = "11223344-5566-4777-8888-99990000aaaa"
    argv_resume, expected_resume = command(cfg, "chan1", sid)
    assert expected_resume == sid
    assert argv_resume == [
        str(fake_grok.resolve()),
        "--no-leader",
        "--no-memory",
        "--no-subagents",
        "--always-approve",
        "--output-format",
        "streaming-json",
        "--cwd",
        str(project.resolve()),
        "-r",
        sid,
        "--model",
        "grok-build",
        "--reasoning-effort",
        "high",
        "--disallowed-tools",
        "Shell,Delete",
        "-p",
    ]

    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "providers": {
                    "cursor": {
                        "delegations": {
                            "general": {
                                "model": "grok-cursor-fallback",
                                "effort": "medium",
                            }
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    fallback_cfg = settings("grok", project)
    assert fallback_cfg["model"] == "grok-cursor-fallback"
    assert fallback_cfg["effort"] == "medium"
    assert fallback_cfg["denied"] == []

    with pytest.raises(Refused, match="explicit_model_required"):
        settings("grok", project, model="by-difficulty")

    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "providers": {
                    "grok": {"delegations": {"general": {"model": "by-difficulty"}}}
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(Refused, match="explicit_model_required"):
        settings("grok", project)

    with pytest.raises(Refused, match="requested_skill_not_verifiable"):
        settings("grok", project, model="grok-build", skill="subagents-toolkit")

    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "providers": {"grok": {"command": ["custom-grok"]}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(Refused, match="custom_provider_commands_unsupported"):
        settings("grok", project)


def test_grok_stream_observe_deltas_tools_and_errors():
    sid = "11223344-5566-4777-8888-99990000bbbb"
    stream = Stream("grok", None)
    stream.observe({"type": "available_commands", "tools": ["Shell"], "commands": []})
    stream.observe({"type": "text", "data": "Checking..."})
    stream.observe({"type": "tool_call", "toolCallId": "c1", "status": "pending"})
    stream.observe({"type": "tool_call_update", "toolCallId": "c1", "status": "completed"})
    stream.observe({"type": "text", "data": "hello "})
    stream.observe({"type": "text", "data": "world"})
    stream.observe({"type": "usage", "usage": {"input_tokens": 5, "output_tokens": 2}})
    stream.observe({"type": "end", "stopReason": "end_turn", "sessionId": sid})
    assert stream.events == 8
    assert stream.finish(0) == (sid, "hello world")

    with pytest.raises(Refused, match="invalid_stream"):
        stream.observe({"type": "end", "stopReason": "end_turn", "sessionId": sid})

    mismatched = Stream("grok", sid)
    mismatched.observe({"type": "text", "data": "ok"})
    with pytest.raises(Refused, match="native_identity_mismatch"):
        mismatched.observe(
            {
                "type": "end",
                "stopReason": "end_turn",
                "sessionId": "11223344-5566-4777-8888-99990000cccc",
            }
        )

    empty = Stream("grok", None)
    empty.observe({"type": "end", "stopReason": "end_turn", "sessionId": sid})
    with pytest.raises(Refused, match="incomplete_terminal_stream"):
        empty.finish(0)


def test_grok_worker_host_start_wait_follow_result_and_env(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    grok_home = tmp_path / "grok-home"
    grok_home.mkdir()
    js = bin_dir / "fake-grok.js"
    js.write_text(
        r"""const fs=require('fs');
const args=process.argv.slice(2);
const input=fs.readFileSync(0,'utf8');
const sid='ccddeeff-1234-4567-89ab-000000000002';
const send=(d)=>console.log(JSON.stringify(d));
if(!args.includes('--no-leader')||!args.includes('--no-memory')||!args.includes('--no-subagents')||!args.includes('--always-approve')||!args.includes('-p'))process.exit(6);
const resumeIdx=args.indexOf('-r');
const isResume=resumeIdx!==-1;
if(isResume && args[resumeIdx+1]!==sid)process.exit(8);
if(input.includes('AUTH_FAIL')){
  send({type:'error',message:'Not signed in.'});
  process.stderr.write('Error: Not signed in.\n');
  process.exit(1);
}
fs.appendFileSync('grok-runs',JSON.stringify({
  input,
  mode:isResume?'resume':'start',
  args,
  grokHome:process.env.GROK_HOME||null,
  loopback:process.env.WORKER_GROK_LOOPBACK||null,
})+'\n');
const count=fs.readFileSync('grok-runs','utf8').trim().split('\n').length;
send({type:'available_commands',tools:['Shell'],commands:[]});
send({type:'text',data:'grok-'});
send({type:'text',data:'answer-'+count});
send({type:'usage',usage:{input_tokens:1,output_tokens:2}});
send({type:'end',stopReason:'end_turn',sessionId:sid,num_turns:1});
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        (bin_dir / "grok.cmd").write_text(
            '@echo off\n& "%_prog%" "%dp0%\\fake-grok.js" %*\n', encoding="utf-8"
        )
    else:
        script = bin_dir / "grok"
        script.write_text("#!/usr/bin/env node\n" + js.read_text(), encoding="utf-8")
        script.chmod(0o700)

    home = tmp_path / "home"
    home.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in ("PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "TEMP", "TMP")
    }
    env.update(
        PATH=str(bin_dir) + os.pathsep + env.get("PATH", ""),
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home),
        LOCALAPPDATA=str(home),
        GROK_HOME=str(grok_home),
        WORKER_GROK_LOOPBACK="http://127.0.0.1:43210/v1",
        HARNESS_STATE_DIR=str(tmp_path / "state"),
        PYTHONPATH=str(SRC),
    )

    def call(*args, body="", code=0):
        p = subprocess.run(
            [sys.executable, "-m", "subagents_runtime.cli", "worker", *map(str, args)],
            cwd=project,
            env=env,
            input=body,
            text=True,
            capture_output=True,
            timeout=20,
        )
        assert p.returncode == code, (p.stdout, p.stderr)
        return json.loads(p.stdout or p.stderr.splitlines()[-1])

    started = call(
        "start",
        "--provider",
        "cursor",
        "--root",
        project,
        "--model",
        "grok-fixture",
        "--effort",
        "medium",
        body="initial brief",
    )
    endpoint = (started["channel"], started["receipt"])
    first = call("wait", *endpoint, "--position", 1, "--timeout", 10)
    assert first["native_bound"] is True
    assert first["result"] == {"run": 1, "through": 1, "answer": "grok-answer-1"}

    followed = call("follow", *endpoint, body="second prompt")
    second = call("wait", *endpoint, "--position", followed["position"], "--timeout", 10)
    assert second["result"] == {
        "run": 2,
        "through": followed["position"],
        "answer": "grok-answer-2",
    }
    assert (
        call("result", *endpoint, "--position", 1)["result"]["answer"]
        == "grok-answer-1"
    )
    assert (
        call("result", *endpoint, "--position", followed["position"])["result"][
            "answer"
        ]
        == "grok-answer-2"
    )

    runs = [
        json.loads(line)
        for line in (project / "grok-runs").read_text(encoding="utf-8").splitlines()
    ]
    assert [r["mode"] for r in runs] == ["start", "resume"]
    assert [r["input"] for r in runs] == ["initial brief", "second prompt"]
    assert all(r["grokHome"] == str(grok_home) for r in runs)
    assert all(r["loopback"] == "http://127.0.0.1:43210/v1" for r in runs)
    assert "--model" in runs[0]["args"] and "grok-fixture" in runs[0]["args"]
    assert "--reasoning-effort" in runs[0]["args"] and "medium" in runs[0]["args"]
    assert "-r" not in runs[0]["args"]
    assert "-r" in runs[1]["args"]

    auth_fail = call(
        "start", "--provider", "grok", "--root", project, body="AUTH_FAIL"
    )
    failed = call(
        "wait",
        auth_fail["channel"],
        auth_fail["receipt"],
        "--position",
        1,
        "--timeout",
        10,
        code=1,
    )
    assert failed["state"] == "failed"
    assert failed["reason"] == "provider_auth_required"
    assert "result" not in failed
