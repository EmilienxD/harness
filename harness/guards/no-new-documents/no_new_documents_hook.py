#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
import sys
import tomllib
from pathlib import Path
from typing import Any


CONFIG_NAME = "no-new-documents.toml"
DRAFTS_DIR = Path(".harness/doc-drafts")

CLAUDE = "claude"
CHATGPT = "chatgpt"
PI = "pi"
ANTIGRAVITY = "antigravity"
GROK = "grok"
COMMAND_PREFIX = {CLAUDE: "/", CHATGPT: "$", PI: "/", ANTIGRAVITY: "/", GROK: "/"}

PROVIDER = CLAUDE


def _config_sources(root: Path) -> list[Path]:
    personal = Path(os.environ.get("HARNESS_PI_SUPPORT_DIR", Path(__file__).parent)) / CONFIG_NAME
    candidates = [
        personal if personal.is_file() else Path(__file__).with_name(CONFIG_NAME),
        Path.home() / ".harness" / "guards" / CONFIG_NAME,
        root / ".harness" / "guards" / CONFIG_NAME,
    ]
    sources: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        key = candidate.resolve()
        if key not in seen and candidate.is_file():
            seen.add(key)
            sources.append(candidate)
    return sources


ADD_FILE = re.compile(r"^\*\*\* Add File: (.+)$", re.MULTILINE)
REDIRECTION = re.compile(
    r"(?:^|\s)(?:\d?>{1,2})\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))"
)
POWERSHELL_NEW_FILE = re.compile(
    r"\bNew-Item\b(?=[^;&|]*-ItemType\s+File\b)[^;&|]*"
    r"-(?:LiteralPath|Path)\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))",
    re.IGNORECASE,
)
BASH_TOUCH = re.compile(
    r"(?:^|[;&|]\s*)touch\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))\s*(?:$|[;&|])"
)
POWERSHELL_CONTENT = re.compile(
    r"\b(?:Set-Content|Add-Content)\b[^;&|]*?-(?:LiteralPath|Path)\s+"
    r"(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))",
    re.IGNORECASE,
)
POWERSHELL_OUT_FILE = re.compile(
    r"\bOut-File\b[^;&|]*?-FilePath\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))",
    re.IGNORECASE,
)
MOVE_OR_COPY = re.compile(
    r"(?:^|[;&|]\s*)(?:mv|cp|move|copy|Move-Item|Copy-Item)\s+([^;&|]+)", re.IGNORECASE
)
SHELL_TOKEN = re.compile(r"\"([^\"]*)\"|'([^']*)'|(\S+)")
DRAFT_COMMAND = re.compile(r"(?<!\S)[$@/](approve|reject)-doc-draft(?=\s|$)(.*)$", re.DOTALL)
CWD_CHANGE = re.compile(r"(?:^|[;&|]\s*)(?:cd|chdir|Set-Location|Push-Location)\b", re.IGNORECASE)


def _configuration(root: Path) -> tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...]]:
    protected: list[re.Pattern[str]] = []
    unprotected: list[re.Pattern[str]] = []
    for source in _config_sources(root):
        try:
            data = tomllib.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            continue
        if data.get("version") != 1:
            continue
        for key, compiled in (("protected", protected), ("unprotected", unprotected)):
            raw_patterns = data.get(key, [])
            if not isinstance(raw_patterns, list):
                continue
            for item in raw_patterns:
                if isinstance(item, str):
                    pattern = _compile_pattern(item)
                    if pattern is not None:
                        compiled.append(pattern)
    return tuple(protected), tuple(unprotected)


def _is_cursor_schema(payload: object) -> bool:
    return isinstance(payload, dict) and (
        "cursor_version" in payload or "conversation_id" in payload
    )


def _event_name(payload: dict[str, Any]) -> str:
    return str(payload.get("hook_event_name") or payload.get("hookEventName") or "")


def _session_id(payload: dict[str, Any]) -> str:
    return str(
        payload.get("session_id")
        or payload.get("sessionId")
        or payload.get("conversation_id")
        or "unknown"
    )


def _grok_root(payload: dict[str, Any]) -> Path:
    for key in ("workspaceRoot", "workspace_root"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return Path(value).resolve()
    roots = payload.get("workspace_roots")
    if isinstance(roots, list):
        for entry in roots:
            if isinstance(entry, str) and entry.strip():
                return Path(entry).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    for env_key in ("GROK_WORKSPACE_ROOT", "CURSOR_PROJECT_DIR"):
        env_value = os.environ.get(env_key)
        if isinstance(env_value, str) and env_value.strip():
            return Path(env_value).resolve()
    return Path.cwd().resolve()


def _root(payload: dict[str, Any]) -> Path:
    if PROVIDER == GROK:
        return _grok_root(payload)
    project = os.environ.get("CLAUDE_PROJECT_DIR") if PROVIDER == CLAUDE else None
    if project:
        return Path(project).resolve()
    if PROVIDER == PI and isinstance(payload.get("cwd"), str) and payload["cwd"]:
        return Path(payload["cwd"]).resolve()
    return Path.cwd().resolve()


def _relative_parts(path_text: str, root: Path) -> tuple[str, ...] | None:
    candidate = Path(path_text)
    try:
        resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
        relative = resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    return tuple(relative.parts)


def _compile_pattern(pattern: str) -> re.Pattern[str] | None:
    pattern = pattern.strip().replace("\\", "/")
    if not pattern or pattern.startswith("/") or ".." in pattern.split("/"):
        return None
    anchored = "/" in pattern and not pattern.startswith("**/")
    directory = pattern.endswith("/")
    pattern = pattern.rstrip("/") if directory else pattern
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern[i:i + 2] == "**":
            if i + 2 < len(pattern) and pattern[i + 2] == "/":
                out.append("(?:[^/]+/)*")
                i += 3
            else:
                out.append(".*")
                i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    body = "".join(out) + ("(?:/.*)?" if directory else "")
    return re.compile(("^" if anchored else "^(?:[^/]+/)*") + body + "$")


def _is_protected(parts: tuple[str, ...], patterns: tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...]]) -> bool:
    path = "/".join(parts)
    protected, unprotected = patterns
    return any(pattern.match(path) for pattern in protected) and not any(pattern.match(path) for pattern in unprotected)


def _literal_path(groups: tuple[str | None, ...]) -> str | None:
    value = next((item for item in groups if item), None)
    if value is None or any(marker in value for marker in ("$", "%", "*", "?", "`")):
        return None
    return value


def _move_or_copy_targets(arguments: str, root: Path) -> list[str]:
    sources: list[str] = []
    positional: list[str] = []
    destination: str | None = None
    tokens = [match.groups() for match in SHELL_TOKEN.finditer(arguments)]
    index = 0
    while index < len(tokens):
        quoted = tokens[index][0] is not None or tokens[index][1] is not None
        value = _literal_path(tokens[index])
        if value is None:
            return []
        flag = value.lower() if not quoted and value.startswith("-") else None
        if flag in {"-destination", "-path", "-literalpath"} and index + 1 < len(tokens):
            named = _literal_path(tokens[index + 1])
            if named is None:
                return []
            if flag == "-destination":
                destination = named
            else:
                sources.append(named)
            index += 2
            continue
        if flag is None:
            positional.append(value)
        index += 1
    if destination is None:
        if len(positional) < 2:
            return []
        destination = positional.pop()
    sources.extend(positional)
    target = Path(destination) if Path(destination).is_absolute() else root / destination
    if destination.endswith(("/", "\\")) or target.is_dir():
        return [str(target / Path(source).name) for source in sources]
    return [destination]


def _shell_candidates(command: str, root: Path) -> list[str]:
    if CWD_CHANGE.search(command):
        return []
    candidates = [
        path
        for match in REDIRECTION.finditer(command)
        if (path := _literal_path(match.groups())) is not None
    ]
    for pattern in (BASH_TOUCH, POWERSHELL_NEW_FILE, POWERSHELL_CONTENT, POWERSHELL_OUT_FILE):
        candidates.extend(
            path
            for match in pattern.finditer(command)
            if (path := _literal_path(match.groups())) is not None
        )
    for match in MOVE_OR_COPY.finditer(command):
        candidates.extend(_move_or_copy_targets(match.group(1), root))
    return candidates


def _prepare_drafts(root: Path) -> None:
    drafts = root / DRAFTS_DIR
    if not _safe_child(drafts, root):
        raise ValueError("draft directory must not traverse symbolic links or junctions")
    drafts.mkdir(parents=True, exist_ok=True)
    ignore = drafts / ".gitignore"
    try:
        with ignore.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write("*\n")
    except FileExistsError:
        pass


def draft_guidance(path: str, root: Path, provider: str, *, tool_cwd: Path | None = None) -> str:
    draft = f"{DRAFTS_DIR.as_posix()}/{path}"
    if tool_cwd is not None and tool_cwd.resolve() != root:
        draft = (root / draft).as_posix()
    try:
        _prepare_drafts(root)
    except (OSError, ValueError):
        pass
    existing = (
        "A draft already exists there; update it instead of starting over. "
        if (root / draft).exists()
        else ""
    )
    prefix = COMMAND_PREFIX[provider]
    if provider == GROK:
        return (
            f"New doc `{path}` needs approval. Write a draft at `{draft}` instead "
            f"(do not move/copy it). {existing}Tell the user: "
            f"`{prefix}approve-doc-draft {path}` or `{prefix}reject-doc-draft {path}`."
        )
    return (
        f"Creating the new document `{path}` requires the user's approval. Write it as a "
        f"draft at `{draft}` instead. {existing}Never move or copy the draft into place "
        "yourself, and do not create the document at another path. Continue any other work. "
        "In your final response, tell the user the draft is ready and why you want to add "
        f"it. They approve it with `{prefix}approve-doc-draft {path}`, discard it with "
        f"`{prefix}reject-doc-draft {path}`, or reply with feedback for you to apply to "
        "the draft."
    )


def _deny(path: str, root: Path, tool_cwd: Path, *, cursor_schema: bool = False) -> None:
    _deny_reason(draft_guidance(path, root, PROVIDER, tool_cwd=tool_cwd), cursor_schema=cursor_schema)


def _deny_reason(reason: str, *, cursor_schema: bool = False) -> None:
    if PROVIDER == GROK:
        if cursor_schema:
            print(json.dumps({
                "permission": "deny",
                "user_message": reason,
                "agent_message": reason,
            }))
        else:
            print(json.dumps({"decision": "deny", "reason": reason}))
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


def _allow_tool(*, cursor_schema: bool = False) -> None:
    if PROVIDER == GROK:
        print(json.dumps({"permission": "allow"} if cursor_schema else {}))


def new_document(
    candidates: list[str], root: Path, patterns: tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...]], *, strict_paths: bool = False,
) -> str | None:
    for file_path in candidates:
        candidate = Path(file_path) if Path(file_path).is_absolute() else root / file_path
        resolved = _relative_parts(file_path, root)
        paths = [resolved] if resolved is not None else []
        if strict_paths:
            try:
                logical = tuple(Path(os.path.abspath(candidate)).relative_to(root).parts)
            except ValueError:
                logical = None
            if logical is not None and Path(*logical[:len(DRAFTS_DIR.parts)]) == DRAFTS_DIR:
                if not _safe_child(candidate, root):
                    raise ValueError("draft path must not traverse symbolic links or junctions")
                continue
            if logical is not None:
                paths.insert(0, logical)
        paths = [parts for parts in paths if Path(*parts[:len(DRAFTS_DIR.parts)]) != DRAFTS_DIR]
        if not paths or candidate.exists():
            continue
        for parts in paths:
            if _is_protected(parts, patterns):
                return "/".join(parts)
    return None


def guard_tool(payload: dict[str, Any]) -> int:
    cursor_schema = _is_cursor_schema(payload)
    tool_input = payload.get("tool_input")
    if tool_input is None and PROVIDER == GROK and "toolInput" in payload:
        tool_input = payload.get("toolInput")
    if not isinstance(tool_input, dict):
        raise ValueError("file action must contain tool_input")
    tool_name = payload.get("tool_name")
    if tool_name is None and PROVIDER == GROK:
        tool_name = payload.get("toolName")
    if not isinstance(tool_name, str):
        raise ValueError("file action must contain a tool name")
    root = _root(payload)
    raw_cwd = (
        tool_input.get("workdir")
        or tool_input.get("working_directory")
        or tool_input.get("cwd")
        or payload.get("cwd")
        or "."
    )
    tool_cwd = root / (raw_cwd if isinstance(raw_cwd, str) and raw_cwd else ".")
    candidates: list[str] = []
    if tool_name in {"Write", "write", "Edit", "StrReplace", "search_replace"}:
        file_path = tool_input.get("file_path") or tool_input.get("path")
        if not isinstance(file_path, str) or not file_path:
            raise ValueError(f"{tool_name} input must contain a file path")
        candidates.append(file_path)
    elif tool_name == "apply_patch":
        command = tool_input.get("command") or tool_input.get("patch")
        if not isinstance(command, str):
            raise ValueError("apply_patch input must contain a patch")
        candidates.extend(match.group(1).strip() for match in ADD_FILE.finditer(command))
    elif tool_name in {"Bash", "PowerShell", "Shell", "run_terminal_command"}:
        command = tool_input.get("command")
        if command is None and "cmd" in tool_input:
            command = tool_input.get("cmd")
        if not isinstance(command, str):
            raise ValueError("shell input must contain a command")
        candidates.extend(_shell_candidates(command, tool_cwd))
    if not candidates:
        _allow_tool(cursor_schema=cursor_schema)
        return 0
    patterns = _configuration(root)
    path = new_document([str(tool_cwd / candidate) for candidate in candidates], root, patterns)
    if path is not None:
        _deny(path, root, tool_cwd, cursor_schema=cursor_schema)
    else:
        _allow_tool(cursor_schema=cursor_schema)
    return 0


def _block_prompt(message: str, *, cursor_schema: bool = False) -> int:
    if PROVIDER == GROK:
        if cursor_schema:
            print(json.dumps({"continue": False, "user_message": message}))
        else:
            print(json.dumps({"decision": "block", "reason": message}))
        return 0
    if PROVIDER == CHATGPT:
        print(json.dumps({"decision": "block", "reason": message}))
        return 0
    sys.stderr.write(f"\n\n{message}")
    return 2


def _allow_prompt(*, cursor_schema: bool = False) -> int:
    if PROVIDER == GROK:
        print(json.dumps({"continue": True} if cursor_schema else {}))
    return 0


def _emit_post_context(context: str | None, *, cursor_schema: bool = False) -> int:
    if PROVIDER == GROK:
        if context:
            if cursor_schema:
                print(json.dumps({"additional_context": context}))
            else:
                print(json.dumps({
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": context,
                    }
                }))
        else:
            print(json.dumps({}))
    return 0


def _safe_child(path: Path, root: Path) -> bool:
    try:
        relative = Path(os.path.abspath(path)).relative_to(root)
        current = root
        for part in relative.parts:
            current /= part
            try:
                info = current.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                return False
        return True
    except (OSError, ValueError):
        return False


def _draft_files(root: Path, argument: str) -> list[str]:
    drafts = root / DRAFTS_DIR
    argument = argument.strip().strip("\"'").replace("\\", "/")
    prefix = DRAFTS_DIR.as_posix() + "/"
    if argument.startswith(prefix):
        argument = argument[len(prefix):]
    selected = Path(os.path.abspath(drafts / argument))
    if not _safe_child(drafts, root) or not _safe_child(selected, drafts) or selected == drafts:
        return []
    if selected.is_file():
        return [selected.relative_to(drafts).as_posix()]
    return _drafts_below(selected, drafts)


def _drafts_below(directory: Path, drafts: Path) -> list[str]:
    if not _safe_child(drafts, drafts.parent.parent) or not _safe_child(directory, drafts) or not directory.is_dir():
        return []
    return sorted(
        path.relative_to(drafts).as_posix()
        for path in directory.rglob("*")
        if path.is_file() and path != drafts / ".gitignore"
        and _safe_child(path, drafts)
    )


def _listing(root: Path, command: str) -> str:
    pending = _drafts_below(root / DRAFTS_DIR, root / DRAFTS_DIR)
    if not pending:
        return "No document drafts are pending."
    lines = [f"Pending document drafts (pass a path or directory to {command}):"]
    for target in pending:
        note = "  (a file already exists there)" if (root / target).exists() else ""
        lines.append(f"  {target}{note}")
    return "\n".join(lines)


def _prune_empty(directory: Path, stop: Path) -> None:
    while directory != stop:
        try:
            directory.rmdir()
        except OSError:
            break
        directory = directory.parent


def _approve(root: Path, target: str) -> bool:
    draft = root / DRAFTS_DIR / target
    destination = root / target
    if not _safe_child(draft, root):
        raise ValueError("draft must stay inside the draft directory")
    if not _safe_child(destination, root):
        raise ValueError("document must stay inside the project")
    if destination.exists() or destination.is_symlink():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(draft, destination)
    except FileExistsError:
        return False
    draft.unlink()
    _prune_empty(draft.parent, root / DRAFTS_DIR)
    return True


def _reject(root: Path, target: str) -> bool:
    draft = root / DRAFTS_DIR / target
    if not _safe_child(draft, root):
        raise ValueError("draft must stay inside the draft directory without linked ancestors")
    draft.unlink()
    _prune_empty(draft.parent, root / DRAFTS_DIR)
    return True


def draft_command(root: Path, verb: str, argument: str) -> tuple[str, dict[str, list[str]]]:
    try:
        arguments = shlex.split(argument, posix=False)
    except ValueError:
        return "Invalid quoted draft path.", {}
    if not arguments:
        return _listing(root, f"{verb}-doc-draft"), {}
    done: list[str] = []
    lines: list[str] = []
    for item in arguments:
        targets = _draft_files(root, item)
        if not targets:
            lines.append(f"No draft found for `{item}`.")
        for target in targets:
            try:
                changed = (_approve if verb == "approve" else _reject)(root, target)
            except (OSError, ValueError) as error:
                lines.append(f"Could not {verb} `{target}`: {error}")
                continue
            if not changed:
                lines.append(f"Kept the draft of `{target}`: a file already exists there.")
                continue
            done.append(target)
            lines.append(f"Approved `{target}`." if verb == "approve" else f"Discarded the draft of `{target}`.")
    return "\n".join(lines), ({"approved" if verb == "approve" else "rejected": done} if done else {})


def _notice_path(root: Path, session_id: str) -> Path:
    configured = os.environ.get("HARNESS_STATE_DIR")
    state = Path(configured).expanduser() if configured else Path.home() / ".harness"
    key = hashlib.sha256(f"{root}\0{session_id}".encode("utf-8")).hexdigest()[:24]
    return state / "doc-drafts" / f"{key}.json"


def _record_outcomes(path: Path, outcomes: dict[str, list[str]]) -> None:
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pending = {}
    for verb, targets in outcomes.items():
        pending[verb] = [*pending.get(verb, []), *targets]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pending), encoding="utf-8")


def _flush_notice(path: Path) -> str | None:
    try:
        pending = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
    except (OSError, ValueError):
        return None
    lines = []
    if pending.get("approved"):
        lines.append(
            "Since your last turn, the user approved these document drafts. They now exist "
            "at their final paths and the drafts are gone; edit them there: "
            + ", ".join(f"`{target}`" for target in pending["approved"])
        )
    if pending.get("rejected"):
        lines.append(
            "Since your last turn, the user rejected and deleted these document drafts; do "
            "not recreate them unless asked: "
            + ", ".join(f"`{target}`" for target in pending["rejected"])
        )
    return "\n".join(lines) or None


def _pending_notice(root: Path) -> str | None:
    drafts = _drafts_below(root / DRAFTS_DIR, root / DRAFTS_DIR)
    if not drafts:
        return None
    return (
        "These document drafts are still pending the user's approval or rejection. "
        "They remain under `.harness/doc-drafts/`. If the user requests changes, "
        "revise the drafts: "
        + ", ".join(f"`{target}`" for target in drafts)
    )


def handle_prompt(payload: dict[str, Any]) -> int:
    cursor_schema = _is_cursor_schema(payload)
    text = payload.get("prompt")
    match = DRAFT_COMMAND.search(text) if isinstance(text, str) else None
    if match is None:
        if PROVIDER == GROK:
            return _allow_prompt(cursor_schema=cursor_schema)
        try:
            root = _root(payload)
        except (OSError, UnicodeError, ValueError):
            return 0
        try:
            notices = _notice_path(root, _session_id(payload))
            notice = _flush_notice(notices)
        except Exception:  # noqa: BLE001
            notice = None
        try:
            pending = _pending_notice(root)
        except (OSError, UnicodeError, ValueError):
            pending = None
        context = "\n".join(part for part in (notice, pending) if part)
        if context:
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": context,
                }
            }))
        return 0
    root = _root(payload)
    notices = _notice_path(root, _session_id(payload))
    message, outcomes = draft_command(root, match.group(1), match.group(2))
    if outcomes:
        try:
            _record_outcomes(notices, outcomes)
        except OSError:
            message += "\nThe agent could not be told about this; mention it in your next message."
    return _block_prompt(message, cursor_schema=cursor_schema)


def handle_post_tool(payload: dict[str, Any]) -> int:
    cursor_schema = _is_cursor_schema(payload)
    if PROVIDER != GROK:
        return 0
    try:
        root = _root(payload)
    except (OSError, UnicodeError, ValueError):
        return _emit_post_context(None, cursor_schema=cursor_schema)
    try:
        notices = _notice_path(root, _session_id(payload))
        notice = _flush_notice(notices)
    except Exception:  # noqa: BLE001
        notice = None
    return _emit_post_context(notice, cursor_schema=cursor_schema)


def main() -> int:
    global PROVIDER
    args = sys.argv[1:]
    PROVIDER = (
        GROK if "--grok" in args
        else PI if "--pi" in args
        else CHATGPT if "--" + CHATGPT in args
        else CLAUDE
    )
    payload: object = {}
    try:
        if callable(getattr(sys.stdin, "reconfigure", None)):
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("hook input must be a JSON object")
        event = _event_name(payload)
        if event in {"UserPromptSubmit", "beforeSubmitPrompt"}:
            return handle_prompt(payload)
        if event in {"PostToolUse", "postToolUse"}:
            return handle_post_tool(payload)
        return guard_tool(payload)
    except Exception as error:
        reason = f"Document guard could not check this action ({type(error).__name__}): {error}"
        cursor_schema = _is_cursor_schema(payload)
        event = _event_name(payload) if isinstance(payload, dict) else ""
        if event in {"UserPromptSubmit", "beforeSubmitPrompt"}:
            return _block_prompt(reason, cursor_schema=cursor_schema)
        if event in {"PostToolUse", "postToolUse"}:
            return _emit_post_context(None, cursor_schema=cursor_schema)
        _deny_reason(reason, cursor_schema=cursor_schema)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
