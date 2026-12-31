"""Real ACP initialization/lifecycle probe; no login, no turn, no private config or upstream."""

import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "harness/productivity/subagents/runtime/src"))
from subagents_runtime.worker_acp import Acp
from subagents_runtime.worker_process import Family
from subagents_runtime.worker_providers import Refused, command
from subagents_runtime.worker_host import pump


def main():
    with tempfile.TemporaryDirectory(prefix="harness-worker-agy-") as tmp:
        base = Path(tmp)
        project = base / "project"
        project.mkdir()
        home = base / "home"
        home.mkdir()
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"}
        }
        env.update(
            HOME=str(home),
            USERPROFILE=str(home),
            APPDATA=str(home / "roaming"),
            LOCALAPPDATA=str(home / "local"),
            XDG_CONFIG_HOME=str(home / "config"),
            NO_PROXY="127.0.0.1,localhost",
            HTTPS_PROXY="http://127.0.0.1:1",
            HTTP_PROXY="http://127.0.0.1:1",
            ALL_PROXY="http://127.0.0.1:1",
        )
        config = dict(provider="agy", model=None, effort=None, root=str(project))
        args, _ = command(config, "fixture", None)
        args.extend(
            [
                "--gemini-dir",
                str(home / ".gemini"),
                "--app-data-dir",
                "acp-data",
                "--cloud_code_endpoint",
                "http://127.0.0.1:1",
            ]
        )
        family = Family(args, str(project), env)
        try:
            proc = family.proc
            events = queue.Queue()
            sent = []
            threading.Thread(
                target=pump, args=(proc.stdout, events), daemon=True
            ).start()

            def send(f):
                method = f["method"]
                if method not in ("initialize", "session/new"):
                    raise AssertionError(
                        "an offline challenge must never send an inference prompt"
                    )
                sent.append(method)
                proc.stdin.write(json.dumps(f).encode() + b"\n")
                proc.stdin.flush()

            acp = Acp(config, None, "never sent", send)
            acp.start()
            for _ in range(32):
                e = events.get(timeout=25)
                try:
                    acp.observe(e)
                except Refused as exc:
                    if str(exc) == "agy_session_rejected":
                        assert e.get("error", {}).get("code") == -32000 and sent == [
                            "initialize",
                            "session/new",
                        ]
                    elif str(exc) == "agy_resume_capability_unavailable":
                        assert (
                            sent == ["initialize"]
                            and e.get("result", {}).get("protocolVersion") == 1
                        )
                    else:
                        raise
                    print(
                        json.dumps(
                            {
                                "result": str(exc),
                                "requests": sent,
                                "promptCount": 0,
                                "rpc_error": e.get("error", {}).get("code"),
                            }
                        )
                    )
                    return
            raise AssertionError("no verified native terminal condition")
        finally:
            family.close()


if __name__ == "__main__":
    main()
