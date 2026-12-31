"""Verify the public installer, installed agh and real ACP without signing in or sending a turn."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[4]
EXE = ".exe" if os.name == "nt" else ""
HARNESS = Path(sys.executable).with_name("harness" + EXE)


def check_cancel(launcher, project, env):
    child = subprocess.Popen(
        [launcher, "--fixture-wait"], cwd=project, env=env,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    try:
        deadline = time.monotonic() + 10
        while not (project / "ready").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        assert (project / "ready").exists(), "cancellation fixture did not start"
        child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
        assert child.wait(timeout=10) != 0
        while not (project / "cancelled").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        assert (project / "cancelled").exists(), "native child did not observe cancellation"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def journey(root, *, local):
    project = root / "repo with spaces"
    nested = project / "sous-répertoire"
    nested.mkdir(parents=True)
    home = root / "home"
    home.mkdir()
    tools = root / "bin"
    # Allowlist OS prerequisites; do not pass through paid/auth/provider settings.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "LANG",
    }}
    env.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "local"),
               APPDATA=str(home / "roaming"), XDG_CONFIG_HOME=str(home / "config"),
               HARNESS_STATE_DIR=str(root / "state"), UV_TOOL_BIN_DIR=str(tools),
               UV_TOOL_DIR=str(root / "tools"), UV_NO_CONFIG="1", UV_PYTHON=sys.executable,
               GIT_TERMINAL_PROMPT="0", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    (project / ".git").mkdir()
    fixed_env = {**env, "HTTPS_PROXY": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1",
                 "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": "127.0.0.1,localhost"}
    agh = tools / ("agh" + EXE)
    def run(*cmd, provider=False, stdin=None, status=0):
        result = subprocess.run(cmd, input=stdin, env=fixed_env if provider else env, cwd=nested,
                                capture_output=True, encoding="utf-8", timeout=90)
        if result.returncode != status:
            # Never include native stdout/stderr: either could contain authentication material.
            raise RuntimeError(f"{Path(cmd[0]).name} {cmd[1] if cmd[0] == HARNESS else 'check'}: "
                               f"expected {status}, got {result.returncode}")
        return result
    def manage(operation, platform, *, user=False, status=0):
        return run(HARNESS, *(["--local", str(ROOT)] if local else []), operation,
                   *([] if operation == "upgrade" else ["agent-launcher"]),
                   *([] if user else ["--root", str(project)]), "--scope", "user" if user else "project",
                   "--platform", platform, status=status)
    def launch(*args, **kwargs):
        return run(agh, *args, provider=True, **kwargs)

    assert not agh.exists()
    manage("install", "antigravity", user=True)
    assert not (project / ".harness").exists()
    assert "not enabled" in launch("--version", status=2).stderr
    launch("--hns-init", str(project))
    settings = project / ".harness/agent-launcher/antigravity/config.toml"
    config = settings.parents[1] / "config.py"
    original_config = config.read_text(encoding="utf-8")
    settings.write_text('effort = "medium"\n', encoding="utf-8")
    launch("--hns-init", str(project))
    assert settings.read_text(encoding="utf-8") == 'effort = "medium"\n'
    assert (nested / ".harness").exists() is False
    version = launch("--version").stdout.strip()
    assert version and version[0].isdigit()
    help_text = launch("--help")
    assert "--model" in help_text.stdout + help_text.stderr
    help_text = launch("acp", "--help")
    assert "--stdio" in help_text.stdout + help_text.stderr
    # Noise from a project's trusted config must not enter ACP stdout.
    config.write_text(original_config + "\nprint('fixture notice')\n", encoding="utf-8")
    request = {"jsonrpc": "2.0", "id": 101, "method": "initialize",
               "params": {"protocolVersion": 1, "clientCapabilities": {},
                          "clientInfo": {"name": "harness-fixture", "version": "1"}}}
    response = launch("--no-server", "acp", "--stdio", "--disable-telemetry", "--gemini-dir", str(home / ".gemini"),
                      "--app-data-dir", "acp-data", "--cloud_code_endpoint", "http://127.0.0.1:1",
                      stdin=json.dumps(request) + "\n")
    frames = [json.loads(line) for line in response.stdout.splitlines()]
    assert all(f["jsonrpc"] == "2.0" for f in frames)
    assert [f["result"]["protocolVersion"] for f in frames if f.get("id") == 101] == [1]
    assert "fixture notice" in response.stderr

    fake = root / "fixture child.py"
    fake.write_text(
        "import json, os, signal, sys, time\nfrom pathlib import Path\n"
        "if '--fixture-wait' in sys.argv:\n"
        " def cancel(*_):\n  Path('cancelled').touch(); sys.exit(130)\n"
        " signal.signal(getattr(signal, 'SIGBREAK', signal.SIGTERM), cancel)\n"
        " Path('ready').touch()\n for _ in range(120): time.sleep(.1)\n sys.exit(9)\n"
        "print(json.dumps([os.getcwd(), sys.argv[1:]])); sys.exit(23)\n", encoding="utf-8")
    def command(*parts):
        config.write_text(original_config + f"\nCOMMANDS['antigravity'] = {parts!r}\n", encoding="utf-8")
    command(sys.executable, str(fake))
    values = ["-p", "@répertoire/avec espaces.md", "--", "--effort"]
    assert json.loads(launch(*values, status=23).stdout) == [str(nested), ["--effort", "medium", *values]]
    assert json.loads(launch("-p", "--effort", status=23).stdout)[1][-2:] == ["-p", "--effort"]
    assert launch("--effort=high", status=2).stdout == ""
    settings.write_text("", encoding="utf-8")
    assert json.loads(launch("--model=native", status=23).stdout)[1] == ["--model=native"]
    settings.write_text('bogus = "fixture-secret-do-not-log"\n', encoding="utf-8")
    err = launch(status=2)
    assert "antigravity.settings" in err.stderr and "fixture-secret" not in err.stdout + err.stderr
    settings.write_text('effort = "low"\n', encoding="utf-8")
    command("harness-missing-agy-fixture")
    assert "executable not found" in launch(status=127).stderr
    command(sys.executable, str(fake))
    if os.name == "nt":
        # A CI worker may have no console. Allocate a private, hidden one for
        # the controller and its dedicated child group, never signal the host.
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        controller = subprocess.run([sys.executable, __file__, "--cancel", str(agh)], cwd=nested, env=fixed_env,
                                    creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=info,
                                    capture_output=True, timeout=30)
        if controller.returncode:
            raise AssertionError("isolated cancellation failed: " + controller.stderr.decode(errors="replace"))
    else:
        check_cancel(agh, nested, fixed_env)
    config.write_text(original_config, encoding="utf-8")
    manage("uninstall", "antigravity", user=True)
    assert not agh.exists()

    # Exercise both first/last ownership orders and run the surviving commands.
    # Remove unmanaged fixture starters from consideration by using a fresh project.
    project = root / "ownership"
    nested = project / "nested"
    nested.mkdir(parents=True)
    for order in [("antigravity", "claude", "chatgpt"), ("chatgpt", "claude", "antigravity")]:
        for platform in order:
            manage("install", platform)
            if platform == "antigravity" and order[0] == platform:
                assert not (project / ".claude/skills").exists()
        starter = project / ".harness/agent-launcher/antigravity/config.toml"
        starter.write_text('effort = "low"\n', encoding="utf-8")
        for platform in order:
            manage("upgrade", platform)
        for i, platform in enumerate(order):
            manage("uninstall", platform)
            for remaining in order[i+1:]:
                name = {"antigravity": "agh", "claude": "cch", "chatgpt": "cxh"}[remaining]
                run(tools / (name + EXE), "--hns-render-settings", provider=True)
        assert not agh.exists() and starter.read_text(encoding="utf-8") == 'effort = "low"\n'
        # A second installation must begin in a clean, independent project.
        project = root / "reverse-ownership"
        nested = project / "nested"
        nested.mkdir(parents=True, exist_ok=True)
    print(f"Installed agh: agy {version}, ACP initialize v1, argv, cancellation, ownership and upgrade passed")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--cancel"]:
        check_cancel(sys.argv[2], Path.cwd(), os.environ.copy())
    else:
        for local in (False, True):
            with tempfile.TemporaryDirectory(prefix="harness-agh-") as directory:
                print("Testing local checkout" if local else "Testing published runtime pin", flush=True)
                journey(Path(directory).resolve(), local=local)
