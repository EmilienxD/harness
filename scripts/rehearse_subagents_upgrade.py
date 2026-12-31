"""Rehearse release -> local wheel -> rollback -> retry in a fresh disposable installation.

No developer settings, model endpoints, provider authentication, prompts or native children.
Requires git, uv, npm, Pi, Codex and network access to the ordinary public dependencies/release pin.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import zipfile
from contextlib import closing
from pathlib import Path

from subagents_candidate import PROVIDERS, SKILLS, VERSION, build

ROOT = Path(__file__).resolve().parents[1]
BASE = "b005042577d08941c116b52d06910bd964439087"  # last installer before the channel work
PIN = "383e3c05e5ac182b001fd6d670f6cadb7e6e93d5"
WIN = os.name == "nt"
BIN = "Scripts" if WIN else "bin"
EXE = ".exe" if WIN else ""


def jsonfile(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def logical_db(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return list(db.iterdump())


def seed(state, project):
    inbox = state / "inboxes/example"
    inbox.mkdir(parents=True)
    pending = inbox / "queued.md"
    pending.write_bytes(
        b"---\nmode: auto\nprovider: pi\n---\nAn explicit synthetic pending task.\n"
    )
    with closing(sqlite3.connect(state / "sessions.sqlite3")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(
            "INSERT INTO sessions(id,provider_session_id,cwd) VALUES ('parent','fixture-parent',?)",
            (str(project),),
        )
        for i in (1, 2):
            db.execute(
                "INSERT INTO sessions(id,provider_session_id,cwd,provider,parent_session_id,agent_index) "
                "VALUES (?,?,?,'pi','parent',?)",
                (f"child-{i}", f"fixture-provider-{i}", str(project), i),
            )
        db.execute(
            "INSERT INTO session_delegation(parent_session_id,inbox) VALUES ('parent',?)",
            (str(inbox),),
        )
        for i, status, reply in (
            (1, "pending", None),
            (2, "succeeded", "Retained fixture answer."),
        ):
            db.execute(
                "INSERT INTO requests(id,child_session_id,parent_session_id,task,source_name,state,reply,delivery_id) "
                "VALUES (?,?,'parent','general',?,?,?,?)",
                (
                    f"r{i}",
                    f"child-{i}",
                    f"issued-{i}.md",
                    status,
                    reply,
                    "receipt-of-answer" if reply else None,
                ),
            )
            db.execute(
                "INSERT INTO executions(id,session_id,request_id,backend,state) VALUES (?,?,?,'standalone',?)",
                (f"e{i}", f"child-{i}", f"r{i}", "uncertain" if i == 1 else "exited"),
            )
    return pending


def codex_discovery(env, project, expected):
    """Native metadata discovery only; no thread, turn, credential, trust prompt or model."""
    codex = Path(env["HOME"]) / "codex-fixture"
    codex.mkdir(exist_ok=True)
    env = {
        **env,
        "CODEX_HOME": str(codex),
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "ALL_PROXY": "http://127.0.0.1:1",
    }
    with subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        cwd=project,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as app:
        timer = threading.Timer(25, app.kill)
        timer.start()
        try:

            def call(method, params, n):
                app.stdin.write(
                    json.dumps({"id": n, "method": method, "params": params}) + "\n"
                )
                app.stdin.flush()
                for line in app.stdout:
                    reply = json.loads(line)
                    if reply.get("id") == n:
                        if "result" not in reply:
                            raise RuntimeError(f"Codex rejected {method}; no turn sent")
                        return reply["result"]
                raise RuntimeError(f"Codex ended before {method} returned")

            call(
                "initialize",
                {"clientInfo": {"name": "harness-fixture", "version": "1"}},
                1,
            )
            app.stdin.write('{"method":"initialized"}\n')
            app.stdin.flush()
            (entry,) = call(
                "skills/list", {"cwds": [str(project)], "forceReload": True}, 2
            )["data"]
            discovered = {
                (s["name"], Path(s["path"]).resolve())
                for s in entry["skills"]
                if s["enabled"]
            }
            for name in SKILLS:
                if (name, (expected / name / "SKILL.md").resolve()) not in discovered:
                    raise RuntimeError(
                        "Codex did not discover the expected installed skill layout"
                    )
        finally:
            try:
                app.stdin.close()
                app.wait(timeout=5)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                app.kill()
            finally:
                timer.cancel()


def rehearsal(root, *, pinned=False):
    project, home, state, wheels = [
        root / n for n in ("project", "home", "state", "wheels")
    ]
    for directory in (project, home, state, wheels, root / "temp"):
        directory.mkdir()
    tools = root / "tools"
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "PATHEXT",
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "SYSTEMDRIVE",
            "LANG",
        }
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "roaming"),
        LOCALAPPDATA=str(home / "local"),
        TEMP=str(root / "temp"),
        TMP=str(root / "temp"),
        HARNESS_STATE_DIR=str(state),
        PI_CODING_AGENT_DIR=str(home / "pi-agent"),
        UV_TOOL_DIR=str(tools),
        UV_TOOL_BIN_DIR=str(root / "tool-bin"),
        UV_CACHE_DIR=str(root / "uv-cache"),
        UV_PYTHON=sys.executable,
        UV_NO_CONFIG="1",
        UV_PYTHON_DOWNLOADS="never",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        npm_config_userconfig=os.devnull,
        npm_config_cache=str(root / "npm-cache"),
        npm_config_audit="false",
        npm_config_fund="false",
        PI_OFFLINE="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )

    def run(*cmd, ok=True, data=None, cwd=project):
        r = subprocess.run(
            [str(x) for x in cmd],
            cwd=cwd,
            env=env,
            input=data,
            check=False,
            capture_output=True,
            timeout=180,
        )
        if (r.returncode == 0) != ok:
            # This runner uses synthetic installer data only. Do not log partner output.
            if "partner.py" in str(cmd):
                raise AssertionError("installed channel helper failed")
            raise RuntimeError(
                f"{Path(str(cmd[0])).name} exit {r.returncode}: "
                + (r.stderr or r.stdout).decode("utf-8", "replace")[-2000:]
            )
        return r.stdout.decode("utf-8")

    bundle = root / "baseline.zip"
    run(
        "git",
        "archive",
        "-o",
        bundle,
        BASE,
        "harness",
        "src",
        "pyproject.toml",
        "README.md",
        "LICENSE",
        cwd=ROOT,
    )
    with zipfile.ZipFile(bundle) as z:
        z.extractall(root / "baseline")

    def installed_installer(src, tag):
        folder = wheels / tag
        run("uv", "build", "--wheel", "--out-dir", folder, src)
        venv = root / tag
        run("uv", "venv", venv)
        run(
            "uv",
            "pip",
            "install",
            "--python",
            venv / BIN / ("python" + EXE),
            next(folder.glob("*.whl")),
        )
        return venv / BIN / ("harness" + EXE)

    old = installed_installer(root / "baseline", "old-installer")
    new = installed_installer(ROOT, "new-installer")
    run(
        "uv",
        "build",
        "--out-dir",
        wheels,
        ROOT / "harness/productivity/subagents/runtime",
    )
    (wheel,) = wheels.glob("harness_subagents_runtime*.whl")
    catalogue = build(wheel, root / "preview", tools)
    native = tools / "harness-subagents-runtime" / BIN / ("harness" + EXE)
    native_py = native.with_name("python" + EXE)

    def install(
        op, providers, *, old_version=False, scope="project", ok=True, packages=None
    ):
        out = run(
            *([old] if old_version else [new] if pinned else [new, "--local", catalogue]),
            op,
            *(
                packages
                if packages is not None
                else ([] if op == "upgrade" else ["subagents"])
            ),
            "--scope",
            scope,
            *(["--root", project] if scope == "project" else []),
            *(a for p in providers for a in ("--platform", p)),
            "--json",
            ok=ok,
        )
        return json.loads(out) if ok else None

    def provenance():
        return json.loads(
            run(
                native_py,
                "-c",
                "import importlib.metadata as m;print(m.distribution('harness-subagents-runtime').read_text('direct_url.json'))",
            )
        )

    hooks = {
        "hooks": {
            "Stop": [
                {"hooks": [{"type": "command", "command": "echo unrelated-fixture"}]}
            ]
        }
    }
    csettings, xsettings = (
        project / ".claude/settings.json",
        project / ".codex/hooks.json",
    )
    for p in (csettings, xsettings):
        jsonfile(p, hooks)
    config, global_config = project / ".harness/config.json", state / "config.json"
    for p, model in ((config, "project-choice"), (global_config, "user-choice")):
        jsonfile(p, {"version": 1, "providers": {"pi": {"model": model}}})
    install("install", ["pi"], old_version=True, packages=["prefer-fewer-comments"])
    install("install", PROVIDERS[:3], old_version=True)
    assert provenance()["vcs_info"]["commit_id"] == PIN
    assert (
        "3.1.10" in run(native, "--version")
        and "legacy" not in run(native, "--help").split("{")[-1].split("}")[0]
    )
    run(
        native_py,
        "-c",
        "from subagents_runtime.storage import connect;connect().close()",
    )
    pending = seed(state, project)
    db = state / "sessions.sqlite3"
    baseline = logical_db(db)
    retained = {p: p.read_bytes() for p in (pending, config, global_config)}
    pi_modules = project / ".pi/npm/node_modules"
    transport = pi_modules / "harness-pi-pi-transport/package.json"
    old_pi_toolkit = project / ".pi/skills/subagents-toolkit/SKILL.md"
    assert old_pi_toolkit.is_file()
    assert transport.is_file()
    guard = project / ".harness/guards/prefer-fewer-comments.toml"
    guard.write_bytes(
        guard.read_bytes() + b"\n# developer-owned fixture configuration\n"
    )
    retained[guard] = guard.read_bytes()

    def unchanged():
        assert logical_db(db) == baseline and all(
            p.read_bytes() == b for p, b in retained.items()
        )

    print(
        "old public runtime pin, pending + ready ledger, native IDs, inbox and distinct defaults: verified",
        flush=True,
    )
    # A conflict in the second target is a controlled interruption; even the
    # already reconciled first target must revert, including its uv product.
    collision = project / ".agents/skills/connect-agent/SKILL.md"
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b"unmanaged fixture")
    old_receipts = (state / "receipts.json").read_bytes()
    install("upgrade", PROVIDERS[:3], ok=False)
    assert (
        collision.read_bytes() == b"unmanaged fixture"
        and (state / "receipts.json").read_bytes() == old_receipts
    )
    assert provenance()["vcs_info"]["commit_id"] == PIN
    assert "harness-subagents-hook" in csettings.read_text()
    unchanged()
    collision.rename(
        root / "preserved-unmanaged.md"
    )  # simulated developer decision, never --overwrite
    install("upgrade", PROVIDERS[:3])
    install("install", ["antigravity"])
    assert VERSION in run(native, "--version") and not old_pi_toolkit.exists()
    if pinned:
        assert provenance()["vcs_info"]["commit_id"] == "5527af8ed5f860e4755a529f8c0dced309a611e2"
    else:
        delivered = catalogue / "harness/productivity/subagents" / wheel.name
        assert provenance()["url"] == delivered.as_uri()
        assert hashlib.sha256(delivered.read_bytes()).digest() == hashlib.sha256(wheel.read_bytes()).digest()
    assert (
        json.loads(csettings.read_text()) == hooks
        and json.loads(xsettings.read_text()) == hooks
    )
    assert (
        not (pi_modules / "harness-pi-pi-subagents-toolkit").exists()
        and transport.is_file()
    )
    assert not (
        project / ".agents/skills/reply-to-agent-with-previous-message/SKILL.md"
    ).exists()

    def check(root, *, codex=False, pi=False):
        assert {p.parent.name for p in root.glob("*/SKILL.md")} == set(SKILLS)
        assert all((root / s / "agents/openai.yaml").exists() == codex for s in SKILLS)
        if pi:
            manifest = json.loads((root.parent / "package.json").read_text())["pi"]
            assert not manifest["extensions"] and set(manifest["skills"]) == {
                "skills/" + n for n in SKILLS
            }

    pr = project / ".agents/skills"
    pi_project = pi_modules / "harness-pi-subagents/skills"
    codex_discovery(env, project, pr)
    check(pr, codex=True)
    check(project / ".claude/skills")
    check(pi_project, pi=True)
    assert install("upgrade", PROVIDERS)["summary"]["changes"] == 0
    before = logical_db(db)
    assert json.loads(run(native, "legacy", "inspect"))["by_request_state"] == {
        "pending": 1,
        "succeeded": 1,
    }
    export = root / "private-export.sqlite3"
    run(native, "legacy", "export", "--output", export)
    run(native, "legacy", "export", "--output", export, ok=False)
    assert logical_db(export) == before
    unchanged()
    print(
        "immutable pin" if pinned else "wheel hash",
        "failed upgrade + retry, mixed project receipts, read-only export: verified",
        flush=True,
    )
    # Complete rollback, not a conversion: the original installer selects the
    # actual old pin. Remove preview-only provider first so shared files are free.
    install("uninstall", ["antigravity"])
    check(pr, codex=True)  # Codex still owns both skill and its metadata.
    install("uninstall", PROVIDERS[:3])
    assert not native.exists() and transport.is_file()
    install("install", PROVIDERS[:3], old_version=True)
    assert (
        provenance()["vcs_info"]["commit_id"] == PIN
        and "harness-subagents-hook" in csettings.read_text()
    )
    assert old_pi_toolkit.is_file()
    unchanged()
    install("upgrade", PROVIDERS[:3])
    install("install", ["antigravity"])
    install("install", PROVIDERS, scope="user")
    for p, codex, pi in [
        (home / ".claude/skills", False, False),
        (home / ".agents/skills", True, False),
        (home / ".gemini/config/skills", False, False),
        (home / "pi-agent/npm/node_modules/harness-pi-subagents/skills", False, True),
    ]:
        check(p, codex=codex, pi=pi)
    assert install("upgrade", PROVIDERS, scope="user")["summary"]["changes"] == 0

    # Exercise the actual installed project and user helpers without an editor,
    # MCP, provider authentication, terminal spawn or transcript ingestion.
    def partner(path, *args, data=None):
        return json.loads(
            run(sys.executable, path / "scripts/partner.py", *args, data=data)
        )

    parent = partner(pr / "subagents-toolkit", "invite", data=b"fixture brief")
    for body in (b"one", b"two"):
        partner(
            pr / "subagents-toolkit",
            "send",
            parent["channel"],
            parent["receipt"],
            data=body,
        )
    endpoint = partner(
        pi_project / "connect-agent",
        "connect",
        data=parent["invitation"].encode() + b"\n",
    )
    assert [m["body"] for m in endpoint["messages"]] == ["fixture brief", "one", "two"]
    partner(
        home / ".gemini/config/skills/reply-to-agent",
        "send",
        parent["channel"],
        endpoint["receipt"],
        data=b"selected answer",
    )
    hist = partner(
        home / ".claude/skills/subagents-toolkit",
        "wait",
        parent["channel"],
        parent["receipt"],
        "--after",
        "3",
        "--timeout",
        "0",
    )
    assert [m["body"] for m in hist["messages"]] == ["selected answer"]
    assert (
        partner(pr / "subagents-toolkit", "recover", parent["receipt"])["messages"][-1][
            "body"
        ]
        == "selected answer"
    )
    install("uninstall", ["chatgpt"])
    check(pr)
    install("uninstall", ["antigravity"])
    assert not (pr / "connect-agent/SKILL.md").exists()
    install("uninstall", ["pi", "claude"])
    assert native.is_file() and transport.is_file()
    install("uninstall", list(reversed(PROVIDERS)), scope="user")
    assert not native.exists() and not (root / "tool-bin" / ("harness" + EXE)).exists()
    assert (
        json.loads(csettings.read_text()) == hooks
        and json.loads(xsettings.read_text()) == hooks
    )
    assert not (pi_modules / "harness-pi-subagents/package.json").exists()
    assert (pi_modules / "harness-pi-prefer-fewer-comments/package.json").is_file()
    unchanged()
    # A plain checkout must deliver the same skills with its local runtime.
    source_project = root / "plain-source-override"
    source_project.mkdir()
    for op in ("install", "uninstall"):
        run(
            new,
            "--local",
            ROOT,
            op,
            "subagents",
            "--platform",
            "claude",
            "--root",
            source_project,
            "--json",
        )
        if op == "install":
            assert (
                provenance()["url"]
                == (ROOT / "harness/productivity/subagents/runtime").as_uri()
            )
            assert VERSION in run(native, "--version")
            check(source_project / ".claude/skills")
    assert not native.exists()
    unchanged()
    print(
        "full release rollback + retry; clean user install, package helpers, reverse/last-owner removal: verified",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pinned", action="store_true", help="Use the shipped catalogue instead of the wheel overlay")
    with tempfile.TemporaryDirectory(prefix="h51-") as tmp:
        rehearsal(Path(tmp).resolve(), pinned=parser.parse_args().pinned)
