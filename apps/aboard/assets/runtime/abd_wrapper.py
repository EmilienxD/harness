
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Any


def _npm_shim_command(shim: str, args: list[str]) -> list[str] | None:
    try:
        with open(shim, encoding="utf-8") as handle:
            contents = handle.read(65_537)
    except (OSError, UnicodeError):
        return None
    if len(contents) > 65_536:
        return None
    match = re.search(
        r'&\s+"%_prog%"\s+"%dp0%\\([^"\r\n]+\.js)"\s+%\*\s*$',
        contents,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if match is None:
        return None
    shim_root = os.path.realpath(os.path.dirname(shim))
    entry = os.path.realpath(os.path.join(shim_root, *match.group(1).split("\\")))
    try:
        if os.path.commonpath((shim_root, entry)) != shim_root or not os.path.isfile(entry):
            return None
    except ValueError:
        return None
    local_node = os.path.join(shim_root, "node.exe")
    node = local_node if os.path.isfile(local_node) else shutil.which("node.exe")
    if node is None:
        return None
    return [node, entry, *args]


def _native_executable(command: str) -> str | None:
    if os.path.isabs(command) or os.path.dirname(command):
        return None
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        for suffix in (".exe", ".com"):
            candidate = os.path.join(directory, f"{command}{suffix}")
            if os.path.isfile(candidate):
                return candidate
    return None


def _executable(command: list[str]) -> list[str]:
    if os.name != "nt":
        return command
    resolved = shutil.which(command[0])
    if resolved is None:
        return command
    if os.path.splitext(resolved)[1].lower() in {".cmd", ".bat"}:
        npm_command = _npm_shim_command(resolved, command[1:])
        if npm_command is not None:
            return npm_command
        native = _native_executable(command[0])
        if native is not None:
            return [native, *command[1:]]
        raise OSError(
            f"{command[0]} resolves to the script shim {resolved}, which cannot receive this "
            "command line unchanged. Install a native executable for it, or put one earlier on PATH."
        )
    return [resolved, *command[1:]]


def main() -> int:
    args: list[str] = sys.argv[1:]
    request_delivery: bool
    if len(args) == 3 and args[1] == "--request":
        request_delivery = True
        request_path: str = args[2]
        claimed_path: str = f"{request_path}.claimed-{os.getpid()}"
        try:
            os.replace(request_path, claimed_path)
            with open(claimed_path, "r", encoding="utf-8") as handle:
                request: Any = json.load(handle)
            loaded_command: Any = request.get("command") if isinstance(request, dict) else None
            if not isinstance(loaded_command, list) or not loaded_command or not all(
                isinstance(token, str) and token for token in loaded_command
            ):
                return 2
            command: list[str] = loaded_command
        except FileNotFoundError:
            print(
                "This agent command can only be run once. Resume it from the Recent Activity section, "
                "or create a new agent from the Run Agent section.",
                file=sys.stderr,
            )
            return 2
        except (OSError, json.JSONDecodeError):
            return 2
        finally:
            try:
                os.remove(claimed_path)
            except OSError:
                pass
    elif len(args) >= 3 and args[1] == "--":
        request_delivery = False
        command = args[2:]
    else:
        return 2
    lock_path: str = args[0]

    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    started_at: str = time.strftime("%Y-%m-%dT%H:%M:%S")
    agent_id = os.environ.get("ABOARD_AGENT_ID")

    def write_marker(child_pid: int | None) -> None:
        with open(lock_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "agentId": agent_id,
                    "sessionId": os.environ.get("ABOARD_SESSION_ID"),
                    "wrapperPid": os.getpid(),
                    "childPid": child_pid,
                    "startedAt": started_at,
                },
                handle,
            )

    exit_path: str = os.path.splitext(lock_path)[0] + ".exit"

    def write_exit(exit_code: int | None, error: str | None = None) -> None:
        record: dict[str, Any] = {
            "agentId": os.environ.get("ABOARD_AGENT_ID"),
            "sessionId": os.environ.get("ABOARD_SESSION_ID"),
            "exitCode": exit_code,
            "endedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if error is not None:
            record["error"] = error
        try:
            with open(exit_path, "w", encoding="utf-8") as handle:
                json.dump(record, handle)
        except OSError:
            pass

    write_marker(None)
    exit_code: int | None = None
    spawn_error: str | None = None
    child = None
    native_stream = os.environ.get("ABOARD_HEADLESS_CHATGPT") == "1"
    process_options = (
        {
            "creationflags": subprocess.CREATE_NO_WINDOW,
            "stdin": subprocess.DEVNULL,
            "stderr": sys.stderr,
        }
        if os.name == "nt" and os.environ.get("ABOARD_HEADLESS") == "1"
        else {}
    )
    native_session = None
    native_message = ""
    native_success = False

    def report_native(route: str, payload: dict[str, Any]) -> None:
        subprocess.run(
            [sys.executable, os.path.join(os.path.dirname(__file__), "abd_hook.py"), route],
            input=json.dumps(payload).encode("utf-8"),
            stdout=subprocess.DEVNULL,
            check=False,
            **{key: value for key, value in process_options.items() if key != "stdin"},
        )

    try:
        try:
            child = subprocess.Popen(
                _executable(command),
                **process_options,
                **({"stdout": subprocess.PIPE} if native_stream else {"stdout": sys.stdout} if process_options else {}),
            )
        except OSError as error:
            spawn_error = str(error)
            exit_code = 127
            return exit_code
        write_marker(child.pid)
        execution_id = os.environ.get('HARNESS_EXECUTION_ID')
        if execution_id:
            from subagents_runtime.execution_host import started
            started(execution_id, child.pid)
        if native_stream and child.stdout:
            for line in child.stdout:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "thread.started" and isinstance(event.get("thread_id"), str):
                    native_session = event["thread_id"]
                    if execution_id:
                        from pathlib import Path
                        from subagents_runtime import sessions
                        from subagents_runtime.processes import confirm_startup
                        sessions.bind_observed(native_session, Path.cwd(), "chatgpt", os.environ.get("HARNESS_EXECUTION_MODE", "auto"))
                        confirm_startup(execution_id, child.pid)
                    report_native("session-start", {"hook_event_name": "SessionStart", "session_id": native_session, "source": "startup"})
                item = event.get("item")
                if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    native_message = item["text"]
                if event.get("type") == "turn.completed":
                    native_success = True
                elif event.get("type") == "turn.failed":
                    native_success = False
            exit_code = child.wait()
            if native_session and native_success and exit_code == 0 and native_message:
                report_native("worker-stop", {"hook_event_name": "Stop", "session_id": native_session, "cwd": os.getcwd(), "last_assistant_message": native_message})
            elif native_session:
                report_native("worker-stop-failure", {"hook_event_name": "StopFailure", "session_id": native_session, "cwd": os.getcwd(), "error": "Headless Codex turn failed"})
            return exit_code
        while True:
            try:
                exit_code = child.wait()
                return exit_code
            except KeyboardInterrupt:
                if child.poll() is not None:
                    exit_code = child.returncode
                    return exit_code
    finally:
        provider_alive = child is not None and child.poll() is None
        write_exit(exit_code, spawn_error)
        execution_id = os.environ.get('HARNESS_EXECUTION_ID')
        if execution_id:
            from subagents_runtime.execution_host import exited
            pi_reported = False
            if os.environ.get("ABOARD_PI_SETTLEMENT"):
                try:
                    with open(os.environ["ABOARD_PI_SETTLEMENT"], encoding="utf-8") as handle:
                        pi_reported = json.load(handle).get("executionId") == execution_id
                except (OSError, ValueError, AttributeError):
                    pass
            exited(execution_id, exit_code, provider_alive=provider_alive, spawn_error=spawn_error,
                   result=native_message if native_stream else "",
                   success=native_stream and native_success and exit_code == 0 and bool(native_message),
                   cancelled=not spawn_error and os.environ.get("HARNESS_EXECUTION_MODE") == "interactive",
                   already_reported=pi_reported)
        if provider_alive:
            return 1
        try:
            os.remove(lock_path)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
