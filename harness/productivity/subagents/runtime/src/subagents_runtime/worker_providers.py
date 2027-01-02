
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import uuid

from . import channels
from .processes import native_command
from .roles import NAME
from .sessions import delegation_profile_arguments, launch_configuration, SessionError


class Refused(Exception):
    pass


NAMES = {
    "claude": "claude",
    "codex": "codex",
    "chatgpt": "codex",
    "pi": "pi",
    "agy": "agy",
    "antigravity": "agy",
    "grok": "grok",
    "cursor": "grok",
}
ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def executable(provider):
    candidates = [Path(entry.strip('"')) for entry in os.get_exec_path()]
    if provider == "grok":
        grok_home = os.environ.get("GROK_HOME")
        if grok_home:
            candidates.append(Path(grok_home) / "bin")
        home = (
            os.environ.get("USERPROFILE" if os.name == "nt" else "HOME")
            or os.environ.get("HOME")
        )
        if home:
            candidates.append(Path(home) / ".grok" / "bin")
    for directory in candidates:
        if directory.is_absolute():
            path = shutil.which(str(directory / provider))
            if path:
                return str(Path(path).resolve())
    return None


def profile_paths(provider):
    names = {
        "codex": ("CODEX_HOME",),
        "pi": ("PI_CODING_AGENT_DIR",),
        "claude": ("CLAUDE_CONFIG_DIR",),
        "agy": ("XDG_CONFIG_HOME", "LOCALAPPDATA", "APPDATA"),
        "grok": ("GROK_HOME",),
    }[provider]
    return {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", *names)}


def settings(
    provider, root, model=None, effort=None, skill=None, trusted=False, allow_child=None
):
    provider = NAMES[provider]
    if not root.is_dir():
        raise Refused("invalid_root")
    root = root.resolve(strict=True)
    if provider == "claude" and not trusted:
        raise Refused("already_trusted_root_confirmation_required")
    if skill and (not NAME.fullmatch(skill) or provider != "pi"):
        raise Refused("requested_skill_not_verifiable")
    try:
        config = launch_configuration(root)
        providers_cfg = config.get("providers", {})
        if provider == "grok":
            pc = (
                providers_cfg["grok"]
                if "grok" in providers_cfg
                else providers_cfg.get("cursor", {})
            )
        else:
            pc = providers_cfg.get(
                {"codex": "chatgpt", "agy": "antigravity"}.get(provider, provider), {}
            )
        profile = pc.get("delegations", {}).get("general", {})
        model = model if model is not None else profile.get("model")
        effort = effort if effort is not None else profile.get("effort")
        denied = profile.get("deniedTools", [])
        if not isinstance(denied, list) or not all(
            isinstance(s, str) and s.strip() for s in denied
        ):
            raise Refused("invalid_configuration")
        if denied and provider not in ("claude", "grok"):
            raise Refused("unsupported_restriction")
        if pc.get("command", provider) not in (provider, [provider]):
            raise Refused("custom_provider_commands_unsupported")
    except (SessionError, AttributeError, TypeError, ValueError):
        raise Refused("invalid_configuration") from None
    if model == "by-difficulty":
        if provider not in ("codex", "claude"):
            raise Refused("explicit_model_required")
        try:
            routed = delegation_profile_arguments(
                config, "chatgpt" if provider == "codex" else provider, "general"
            )
            model = routed[routed.index("--model") + 1]
            if not effort:
                if "--effort" in routed:
                    effort = routed[routed.index("--effort") + 1]
                elif "-c" in routed:
                    effort = json.loads(routed[routed.index("-c") + 1].split("=", 1)[1])
        except (SessionError, ValueError, TypeError):
            raise Refused("invalid_configuration") from None
    model = None if model == "inherit" else model
    effort = None if effort == "inherit" else effort
    for value in (model, effort):
        if value is not None and (
            not isinstance(value, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/@+-]{0,255}", value)
        ):
            raise Refused("invalid_selection")
    return dict(
        provider=provider,
        executable=executable(provider),
        profile=profile_paths(provider),
        root=str(root),
        model=model,
        effort=effort,
        denied=denied,
        skill=skill,
        allow_child=NAMES[allow_child] if allow_child else None,
    )


def command(config, channel, native):
    provider = config["provider"]
    if not Path(config["root"]).is_dir():
        raise Refused("root_missing")
    exe = config["executable"] if "executable" in config else executable(provider)
    if not exe or not Path(exe).is_file():
        raise Refused("executable_missing")
    if provider == "agy":
        return native_command(
            [exe, "--no-server", "acp", "--stdio", "--disable-telemetry"]
        ), native
    requested = native or str(uuid.uuid4())
    if not ID.fullmatch(requested):
        raise Refused("invalid_native_identity")
    opts = ["--model", config["model"]] if config["model"] else []
    if config["effort"]:
        opts += (
            [
                "--thinking",
                {"none": "off", "ultra": "max"}.get(config["effort"], config["effort"]),
            ]
            if provider == "pi"
            else ["--reasoning-effort", config["effort"]]
            if provider == "grok"
            else ["--effort", config["effort"]]
        )
    if provider == "codex":
        argv = [
            "exec",
            *(["resume"] if native else []),
            "--json",
            *opts,
            *([native] if native else []),
            "-",
        ]
    elif provider == "claude":
        deny = (
            ["--disallowedTools", ",".join(config["denied"])]
            if config["denied"]
            else []
        )
        argv = [
            "-p",
            "--verbose",
            "--output-format",
            "stream-json",
            "--permission-prompts",
            "none",
            "--prompt-suggestions",
            "false",
            "--resume" if native else "--session-id",
            requested,
            *opts,
            *deny,
        ]
    elif provider == "grok":
        deny = (
            ["--disallowed-tools", ",".join(config["denied"])]
            if config["denied"]
            else []
        )
        argv = [
            "--no-leader",
            "--no-memory",
            "--no-subagents",
            "--always-approve",
            "--output-format",
            "streaming-json",
            "--cwd",
            config["root"],
            *(["-r", requested] if native else []),
            *opts,
            *deny,
            "-p",
        ]
    else:
        directory = channels._root() / "native" / channel
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        session = ["--session-id", requested]
        if native:
            paths = list(directory.glob(f"*_{native}.jsonl"))
            if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file():
                raise Refused("resume_state_missing")
            session = ["--session", str(paths[0])]
        argv = ["--mode", "rpc", "--session-dir", str(directory), *session, *opts]
    return native_command([exe, *argv]), (
        None if provider in ("codex", "grok") and not native else requested
    )


class Stream:
    def __init__(self, provider, expected):
        self.provider, self.expected = provider, expected
        self.native = self.answer = None
        self.done = self.failed = False
        self.events = 0
        self._parts = []

    def identify(self, value):
        if (
            not isinstance(value, str)
            or not ID.fullmatch(value)
            or (self.native and value != self.native)
            or (self.expected and value != self.expected)
        ):
            raise Refused("native_identity_mismatch")
        self.native = value

    def observe(self, event):
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise Refused("invalid_stream")
        self.events += 1
        kind = event["type"]
        if self.provider == "claude":
            if kind == "system" and event.get("subtype") == "init":
                self.identify(event.get("session_id"))
            elif kind == "result":
                if self.done or not self.native:
                    raise Refused("invalid_stream")
                self.identify(event.get("session_id"))
                self.done = True
                self.failed |= (
                    event.get("subtype") != "success"
                    or event.get("is_error") is not False
                    or bool(event.get("permission_denials"))
                    or event.get("stop_reason")
                    not in (None, "end_turn", "stop_sequence")
                )
                self.answer = event.get("result")
            elif kind == "assistant" and event.get("error"):
                self.failed = True
            elif kind == "user":
                content = (event.get("message") or {}).get("content", [])
                if isinstance(content, list) and any(
                    isinstance(b, dict)
                    and b.get("type") == "tool_result"
                    and b.get("is_error")
                    for b in content
                ):
                    self.failed = True
        elif self.provider == "codex":
            if kind == "thread.started":
                self.identify(event.get("thread_id"))
            elif kind in ("error", "turn.failed"):
                self.failed = True
            elif kind == "item.completed":
                item = event.get("item") or {}
                if item.get("status") in ("failed", "declined") or (
                    item.get("type") == "error"
                    and item.get("severity") not in ("warning", "info")
                ):
                    self.failed = True
                if (
                    item.get("type") == "agent_message"
                    and item.get("phase") in (None, "final_answer")
                    and not self.done
                ):
                    self.answer = item.get("text")
            elif kind == "turn.completed":
                if self.done:
                    raise Refused("invalid_stream")
                self.done = True
        elif self.provider == "pi":
            if kind == "tool_execution_end" and event.get("isError"):
                self.failed = True
            if kind == "session":
                self.identify(event.get("id"))
            elif kind == "message_end" and not self.done:
                msg = event.get("message") or {}
                if msg.get("role") == "assistant":
                    stop = msg.get("stopReason")
                    self.failed |= stop in ("aborted", "error", "length")
                    self.answer = (
                        "".join(
                            b.get("text", "")
                            for b in msg.get("content", [])
                            if b.get("type") == "text"
                        )
                        if stop == "stop"
                        else None
                    )
            elif kind == "agent_settled":
                if self.done:
                    raise Refused("invalid_stream")
                self.done = True
                self.failed |= bool(event.get("aborted"))
        elif self.provider == "grok":
            if kind == "error":
                self.failed = True
            elif kind == "text" and not self.done:
                data = event.get("data")
                if isinstance(data, str):
                    self._parts.append(data)
            elif kind == "tool_call" and not self.done:
                self._parts.clear()
                if event.get("status") in ("failed", "declined", "cancelled"):
                    self.failed = True
            elif kind == "tool_call_update":
                raw_output = event.get("rawOutput")
                if event.get("status") in ("failed", "declined", "cancelled") or (
                    isinstance(raw_output, dict)
                    and raw_output.get("rejected") is True
                ):
                    self.failed = True
            elif kind == "end":
                if self.done:
                    raise Refused("invalid_stream")
                self.identify(event.get("sessionId"))
                self.done = True
                self.failed |= event.get("stopReason") not in (
                    None,
                    "end_turn",
                    "stop_sequence",
                )
                self.answer = "".join(self._parts)

    def finish(self, code, resume=False):
        if self.failed or code != 0:
            raise Refused("continuation_failed" if resume else "provider_failed")
        if (
            not self.done
            or not self.native
            or not isinstance(self.answer, str)
            or not self.answer.strip()
        ):
            raise Refused("incomplete_terminal_stream")
        return self.native, self.answer
