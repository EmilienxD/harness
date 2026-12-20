#!/usr/bin/env python3
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from types import SimpleNamespace
from pathlib import Path
from typing import Any, Callable, NamedTuple

COMMIT_PATTERN = re.compile(
    r"(?<!\S)(?:[/$]commit|\[\$commit\]\([^\r\n]+\))(?=$|\s)(?:\s+(.*))?$", re.DOTALL
)

DRY_FLAGS = {"--dry", "-n"}
AI_FLAGS = {"--ai"}


class Flags(NamedTuple):
    dry: bool
    use_ai: bool


WRITE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit", "Update"}

class WriteScan(NamedTuple):
    paths: list[str]
    outside: list[str]
    failed_paths: list[str]
    ignored: list[str]
    records: int
    write_calls: int
    unresolved: list[str]


def split_flags(rest: str) -> tuple[Flags, str]:
    dry = use_ai = False
    while rest:
        stripped = rest.lstrip()
        if not stripped:
            break
        parts = stripped.split(None, 1)
        token = parts[0]
        if token in DRY_FLAGS:
            dry = True
        elif token in AI_FLAGS:
            use_ai = True
        else:
            break
        rest = parts[1] if len(parts) > 1 else ""
    return Flags(dry, use_ai), rest.strip()


def _iter_transcript(transcript_path: str) -> Iterator[dict[str, Any]]:
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(record, dict):
                yield record


def _content_blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    message = record.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    return content if isinstance(content, list) else []



SHELL_TOOLS = {"Bash", "PowerShell"}

NULL_SINKS = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty",
              "nul", "null", "$null", "con", "-"}

REDIRECT = re.compile(
    r"(?:^|(?<=\s))>>?\s*(?![&>|])(\"[^\"]*\"|'[^']*'|[^\s;&|)`<>]+)"
)

HEREDOC_OPEN = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")

QUOTED_TARGETS = [
    re.compile(r"open\s*\(\s*(['\"])(?P<path>[^'\"]+)\1\s*,\s*['\"][rwaxbt+]*[wax+]"),
    re.compile(r"Path\s*\(\s*(['\"])(?P<path>[^'\"]+)\1\s*\)\s*\.\s*write_(?:text|bytes)"),
    re.compile(
        r"(?:writeFile|appendFile|createWriteStream|outputFile)(?:Sync)?"
        r"\s*\(\s*(['\"`])(?P<path>[^'\"`]+)\1"
    ),
    re.compile(r"(?:Bun\.write|Deno\.write\w*)\s*\(\s*(['\"`])(?P<path>[^'\"`]+)\1"),
    re.compile(
        r"\[(?:System\.)?IO\.File\]::(?:Write|Append)\w*\s*\(\s*(['\"])(?P<path>[^'\"]+)\1",
        re.IGNORECASE,
    ),
    re.compile(r"\bof=(?P<path>[^\s;&|)`]+)"),
]

WRITE_SIGNALS = re.compile(
    r"(?:^|[;&|(`\n{])\s*(?:sudo\s+)?(?:tee|patch|dd|truncate|mv|cp|rm|touch)\b"
    r"|\bgit\s+apply\b"
    r"|(?:^|[;&|(`\n{]|\b(?:do|then|else|xargs|exec)\b)\s*(?:sudo\s+)?"
    r"(?:sed|perl|ruby)\b(?=[^;&|`\n]*(?:\s-[A-Za-z]*i\b|\s--in-place))"
    r"|(?:g?awk)\b(?=[^;&|`\n]*inplace)"
    r"|\bopen\s*\([^)]*['\"][rwaxbt+]*[wax+][rwaxbt+]*['\"]"
    r"|\.write_(?:text|bytes)\s*\(|\.writelines\s*\("
    r"|\b(?:writeFile|appendFile|createWriteStream|outputFile)(?:Sync)?\s*\("
    r"|\bBun\.write\s*\(|\bDeno\.write\w*\s*\("
    r"|\b(?:Set-Content|Add-Content|Out-File|Export-Csv|Export-Clixml)\b",
    re.IGNORECASE,
)

SEGMENT_SPLIT = re.compile(r"[;&|\n]+")
LAUNCHERS = {"sudo", "xargs", "time", "nohup", "env", "command"}
PS_WRITE_CMDLETS = {"set-content", "add-content", "out-file", "export-csv", "export-clixml"}
PS_PATH_FLAGS = {"-path", "-filepath", "-literalpath"}
VALUE_FLAGS = {"-e", "-f", "--expression", "--file"}
EXPRESSION_FLAG = re.compile(r"^-[A-Za-z]*[ef][A-Za-z]*$|^--(?:expression|file)=")
COMPUTED = re.compile(r"[$*?`]|%\w+%")
CHANGES_DIR = re.compile(r"(?:^|[;&|(`\n{])\s*(?:cd|pushd|popd|Set-Location)\b", re.IGNORECASE)
NUMERIC = re.compile(r"^[\d.]+$")
WORD_CHAR = re.compile(r"\w")
PATHISH = re.compile(r"[./\\]")


def _clean_token(token: str) -> str:
    token = token.strip()
    if len(token) > 1 and token[0] == token[-1] and token[0] in "\"'":
        token = token[1:-1]
    return token.strip()


def _strip_heredocs(command: str) -> str:
    kept, terminator = [], None
    for line in command.splitlines():
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        kept.append(line)
        opener = None
        for opener in HEREDOC_OPEN.finditer(line):
            pass
        if opener:
            terminator = opener.group(2)
    return "\n".join(kept)


def _tokenize(segment: str) -> list[str]:
    try:
        tokens = shlex.split(segment, posix=False)
    except ValueError:
        tokens = segment.split()
    return [_clean_token(t) for t in tokens if t.strip()]


def _bare_operands(args: Sequence[str]) -> list[str]:
    return [a for a in args if not a.startswith("-")]


def _in_place(args: Sequence[str]) -> bool:
    return any(
        arg == "--in-place" or arg == "inplace"
        or (arg.startswith("-") and not arg.startswith("--") and "i" in arg.lstrip("-"))
        for arg in args
    )


def _editor_operands(name: str, args: Sequence[str]) -> list[str]:
    value_flags = set(VALUE_FLAGS) | ({"-i", "-v"} if name in ("awk", "gawk") else set())
    operands, skip = [], False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg.startswith("-"):
            skip = arg in value_flags
            continue
        operands.append(arg)
    if operands and not any(EXPRESSION_FLAG.match(a) for a in args):
        operands = operands[1:]
    return operands


def _ps_operands(args: Sequence[str]) -> list[str]:
    named, take_next = [], False
    for arg in args:
        if take_next:
            named.append(arg)
            take_next = False
        elif arg.lower() in PS_PATH_FLAGS:
            take_next = True
    if named:
        return named
    for arg in _bare_operands(args):
        if PATHISH.search(arg):
            return [arg]
    return []


def _operand_targets(shell: str) -> tuple[list[str], bool]:
    paths, unreadable = [], False
    for segment in SEGMENT_SPLIT.split(shell):
        tokens = _tokenize(segment)
        while tokens and tokens[0].lower() in LAUNCHERS:
            tokens = tokens[1:]
        if not tokens:
            continue
        name = os.path.basename(tokens[0]).lower()
        args = tokens[1:]

        if name == "tee":
            paths += _bare_operands(args)
        elif name in ("sed", "perl", "ruby", "awk", "gawk"):
            if _in_place(args):
                paths += _editor_operands(name, args)
        elif name in ("mv", "cp", "rm", "touch"):
            paths += _bare_operands(args)
        elif name in PS_WRITE_CMDLETS:
            found = _ps_operands(args)
            paths += found
            unreadable = unreadable or not found
        elif name == "patch" or (name == "git" and args[:1] == ["apply"]):
            unreadable = True
    return paths, unreadable


def shell_write_targets(command: Any) -> tuple[list[str], bool]:
    if not isinstance(command, str) or not command.strip():
        return [], True

    shell = _strip_heredocs(command)
    raw, unreadable = _operand_targets(shell)

    for match in REDIRECT.finditer(shell):
        raw.append(_clean_token(match.group(1)))

    for pattern in QUOTED_TARGETS:
        raw += [_clean_token(m.group("path")) for m in pattern.finditer(command)]

    paths, seen = [], set()
    for path in raw:
        low = path.lower()
        if not path or path in seen or low in NULL_SINKS or low.startswith("/dev/"):
            continue
        if NUMERIC.match(path) or not WORD_CHAR.search(path):
            continue
        if COMPUTED.search(path):
            unreadable = True
            continue
        seen.add(path)
        paths.append(path)

    if paths and CHANGES_DIR.search(shell) and any(
        not (os.path.isabs(p) or p.startswith(("/", "\\"))) for p in paths
    ):
        unreadable = True

    if unreadable:
        return paths, False
    if not paths and WRITE_SIGNALS.search(command):
        return [], False
    return paths, True


def _scan_writes(transcript_path: str, repo_root: str) -> WriteScan | None:
    if not transcript_path or not os.path.isfile(transcript_path):
        return None

    calls: list[tuple[str, str]] = []
    unresolved: list[tuple[str, Any]] = []
    failed_ids: set[str] = set()
    records = 0

    try:
        for record in _iter_transcript(transcript_path):
            records += 1
            record_cwd = record.get("cwd") or repo_root

            for block in _content_blocks(record):
                if not isinstance(block, dict):
                    continue

                block_type = block.get("type")

                if block_type == "tool_result":
                    if block.get("is_error"):
                        tool_use_id = block.get("tool_use_id")
                        if tool_use_id:
                            failed_ids.add(tool_use_id)
                    continue

                if block_type != "tool_use":
                    continue

                name = block.get("name")
                if name not in WRITE_TOOLS and name not in SHELL_TOOLS:
                    continue

                tool_input = block.get("input")
                if not isinstance(tool_input, dict):
                    continue

                tool_use_id = block.get("id") or f"_anon{len(calls)}"

                if name in SHELL_TOOLS:
                    command = tool_input.get("command")
                    targets, resolved = shell_write_targets(command)
                    for target in targets:
                        calls.append((tool_use_id, _abs(target, record_cwd)))
                    if not resolved:
                        unresolved.append((tool_use_id, command))
                    continue

                raw_path = tool_input.get("file_path") or tool_input.get("notebook_path")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    continue

                calls.append((tool_use_id, _abs(raw_path, record_cwd)))
    except OSError:
        return None

    succeeded: list[str] = []
    seen: set[str] = set()
    for tool_use_id, path in calls:
        if tool_use_id in failed_ids or path in seen:
            continue
        seen.add(path)
        succeeded.append(path)

    failed_paths: list[str] = []
    for tool_use_id, path in calls:
        if tool_use_id in failed_ids and path not in seen and path not in failed_paths:
            failed_paths.append(path)

    inside: list[str] = []
    outside: list[str] = []
    for path in succeeded:
        (inside if _is_within(path, repo_root) else outside).append(path)

    paths, ignored = filter_ignored(inside, repo_root)

    unreadable: list[str] = []
    for tool_use_id, command in unresolved:
        text = " ".join(str(command).split())
        if tool_use_id not in failed_ids and text and text not in unreadable:
            unreadable.append(text)

    return WriteScan(
        paths=paths,
        outside=outside,
        failed_paths=failed_paths,
        ignored=ignored,
        records=records,
        write_calls=len(calls),
        unresolved=unreadable,
    )


def _abs(path: str, cwd: str) -> str:
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return os.path.normpath(path)


def changed_paths(scan: WriteScan | None) -> list[str] | None:
    if scan is None or scan.unresolved:
        return None
    return scan.paths or None


def get_changed_paths(transcript_path: str, repo_root: str) -> list[str] | None:
    return changed_paths(_scan_writes(transcript_path, repo_root))


def _is_within(path: str, root: str) -> bool:
    try:
        return not os.path.relpath(path, root).startswith(os.pardir)
    except ValueError:
        return False


def run(cmd: list[str], cwd: str, input: str | None = None) -> subprocess.CompletedProcess[str]:
    if cmd and cmd[0] == "git":
        if len(cmd) > 1 and cmd[1] == "check-ignore":
            return subprocess.run(cmd, cwd=cwd, input=input, capture_output=True, text=True,
                                  env={**os.environ, "GIT_LITERAL_PATHSPECS": "0"})
        cmd = ["git", "--literal-pathspecs", *cmd[1:]]
    return subprocess.run(cmd, cwd=cwd, input=input, capture_output=True, text=True)


def finish(message: str) -> None:
    if PROVIDER == CHATGPT:
        print(json.dumps({"decision": "block", "reason": message.strip()}))
        sys.exit(0)
    sys.stderr.write(f"\n\n{message.strip()}")
    sys.exit(2)


def fail_unhandled_exception(host: str, exc: Exception) -> None:
    _force_utf8_output()
    details = str(exc).strip() or "(no details)"
    if PROVIDER == CHATGPT:
        reason = f"harness commit hook failed in {host}: {exc.__class__.__name__}: {details}"
        if HOOK_EVENT == "PreToolUse":
            output = {"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason,
            }}
        elif HOOK_EVENT == "PostToolUse":
            output = {"continue": False, "stopReason": reason, "systemMessage": reason}
        else:
            output = {"decision": "block", "reason": reason}
        print(json.dumps(output))
        sys.exit(0)
    try:
        sys.stderr.write(
            "\n\n"
            f"harness commit hook failed in {host}; blocking the prompt so "
            "it cannot fall back to the model.\n"
            f"{exc.__class__.__name__}: {details}"
        )
    finally:
        sys.exit(2)


def guarded_main(host: str, entrypoint) -> None:
    try:
        entrypoint()
    except SystemExit:
        raise
    except Exception as exc:
        fail_unhandled_exception(host, exc)


def allow() -> None:
    sys.exit(0)


def resolve_stage_set(paths: Sequence[str], cwd: str) -> tuple[list[str], list[str], list[str]]:
    present = [p for p in paths if os.path.exists(p)]
    missing = [p for p in paths if not os.path.exists(p)]
    deletions, unmatched = [], list(missing)

    if missing:
        tracked = run(["git", "ls-files", "-z", "--", *missing], cwd)
        if tracked.returncode == 0:
            for rel in tracked.stdout.split("\0"):
                if rel.strip():
                    deletions.append(os.path.normpath(os.path.join(cwd, rel)))
            unmatched = [p for p in missing if p not in deletions]

    return present, deletions, unmatched


def filter_ignored(paths: Sequence[str], cwd: str) -> tuple[list[str], list[str]]:
    if not paths:
        return list(paths), []
    result = run(["git", "check-ignore", "--stdin", "-z"], cwd, input="\0".join(paths))
    if result.returncode == 1:
        return list(paths), []
    if result.returncode != 0:
        return list(paths), []
    ignored = {os.path.normpath(p) for p in result.stdout.split("\0") if p.strip()}
    kept = [p for p in paths if os.path.normpath(p) not in ignored]
    return kept, [p for p in paths if os.path.normpath(p) in ignored]


def stage_paths(paths: Sequence[str], cwd: str) -> tuple[subprocess.CompletedProcess[str] | None, list[str]]:
    present, deletions, _ = resolve_stage_set(paths, cwd)
    targets = present + deletions
    if not targets:
        return None, []
    return run(["git", "add", "-A", "--", *targets], cwd), targets


def staged_elsewhere(targets: Sequence[str], repo_root: str) -> list[str]:
    result = run(["git", "diff", "--cached", "--name-only"], repo_root)
    if result.returncode != 0:
        return []
    ours = {os.path.normpath(_rel(p, repo_root)) for p in targets}
    return [
        line for line in result.stdout.splitlines()
        if line.strip() and os.path.normpath(line) not in ours
    ]


def in_merge(repo_root: str) -> bool:
    return run(["git", "rev-parse", "--verify", "-q", "MERGE_HEAD"], repo_root).returncode == 0


def _rel(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root)
    except ValueError:
        return path


def _shorten(text: Any, limit: int = 90) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"



AI_MODEL_DEFAULT = "gemini-3.5-flash-lite"
AI_MODEL = os.environ.get("COMMIT_AI_MODEL", AI_MODEL_DEFAULT)
AI_TIMEOUT_SECONDS = 45
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com"
GEMINI_BASE_URL = (
    os.environ.get("COMMIT_AI_BASE_URL") or DEFAULT_GEMINI_BASE_URL
).rstrip("/")

DIFF_BUDGET = 40000
PER_FILE_FLOOR = 800
CONTEXT_BUDGET = 12000
NEW_FILE_BUDGET = 4000
LOG_SAMPLE = 15

MODEL_TPM_LIMITS = {
    "gemini-2.5-flash-lite": 250_000,
    "gemini-2.5-pro": 0,
    "gemini-3-flash": 250_000,
    "gemini-3.1-pro": 0,
    "gemini-3.1-flash-lite": 250_000,
    "gemini-3.5-flash": 250_000,
    "gemini-3.5-flash-lite": 250_000,
    "gemini-3.6-flash": 250_000,
    "gemini-3.7-flash": 250_000,
}
DEFAULT_TPM_LIMIT = 200_000

CHARS_PER_TOKEN = 3.0

OVERHEAD_TOKENS = 2000

TPM_SAFETY_FRACTION = 0.20

MIN_DIFF_BUDGET = 4000
MIN_CONTEXT_BUDGET = 1000

FIXED_SECTION_CHARS = 6000


class PromptBudget(NamedTuple):
    total: int
    diff: int
    context: int
    tpm: int
    model: str


NOISY_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Cargo.lock", "uv.lock", "composer.lock", "go.sum", "Gemfile.lock",
}
NOISY_SUFFIXES = (".min.js", ".min.css", ".map", ".lock", ".pyc", ".ipynb")

SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED]"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{20,}"), "[REDACTED]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED]"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED]"),
    (
        re.compile(
            r"(?i)\b(api[_\-]?key|secret|token|password|passwd|bearer)"
            r"(\b[\"']?\s*[:=]\s*[\"']?)(\S{8,})"
        ),
        r"\1\2[REDACTED]",
    ),
]

KEY_ENV_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def _commit_config_key(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            config = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, ValueError) as exc:
        raise AiError(f"Invalid Harness config at {path}: {exc}") from exc
    if not isinstance(config, dict) or config.get("version") != 1:
        raise AiError(f"Harness config at {path} must be a version-1 JSON object")
    section = config.get("commit", {})
    if not isinstance(section, dict):
        raise AiError(f"Harness config at {path}: commit must be an object")
    key = section.get("geminiApiKey")
    if key is not None and not isinstance(key, str):
        raise AiError(f"Harness config at {path}: commit.geminiApiKey must be a string")
    return key.strip() if key else None


def key_setup_help(repo_root: str | None) -> str:
    local = os.path.join(repo_root or ".", ".harness", "config.local.json")
    state_dir = os.environ.get("HARNESS_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".harness")
    user = os.path.join(os.path.expanduser(state_dir), "config.json")
    return f"""No Google AI Studio API key found. Get one (the free tier is ample
for commit messages) at https://aistudio.google.com/apikey then pick one:

  1. Harness local config (gitignored for project installs) -- {local}
       {{"version": 1, "commit": {{"geminiApiKey": "your-key-here"}}}}
     Or {user} for every repository.

  2. Environment variable -- shared with every other Gemini tool:
       setx GEMINI_API_KEY "your-key-here"        (Windows, new shells only)
       export GEMINI_API_KEY="your-key-here"      (add to ~/.bashrc / ~/.zshrc)

Checked in the order: live environment, project-local Harness config, then
user-level Harness config. Do not put the key in committed .harness/config.json.

Do NOT paste the key into a prompt. Restart the provider after setting an
environment variable."""


class AiError(Exception):
    pass


class AiMessage(NamedTuple):
    subject: str
    body: str
    reasoning: str
    model: str
    source: dict[str, Any]


def find_api_key(repo_root: str | None = None) -> tuple[str | None, str | None]:
    for var in KEY_ENV_VARS:
        value = (os.environ.get(var) or "").strip()
        if value:
            return value, f"${var}"

    state_dir = os.environ.get("HARNESS_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".harness")
    paths = []
    if repo_root:
        paths.append(os.path.join(repo_root, ".harness", "config.local.json"))
    paths.append(os.path.join(os.path.expanduser(state_dir), "config.json"))
    for path in paths:
        key = _commit_config_key(path)
        if key:
            return key, f"{path} (commit.geminiApiKey)"

    return None, None


def redact(text: str) -> str:
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _is_noisy(rel_path: str) -> bool:
    name = os.path.basename(rel_path)
    return name in NOISY_NAMES or rel_path.endswith(NOISY_SUFFIXES)


def _diff_scope(targets: Sequence[str]) -> list[str]:
    return ["--", *targets] if targets else []


def _untracked(repo_root: str, targets: Sequence[str]) -> list[str]:
    result = run(
        ["git", "status", "--porcelain", "-z", *_diff_scope(targets)], repo_root
    )
    if result.returncode != 0:
        return []
    found = []
    for entry in result.stdout.split("\0"):
        if entry.startswith("?? "):
            found.append(os.path.normpath(os.path.join(repo_root, entry[3:])))
    return found


def _synth_new_file(path: str, repo_root: str) -> str:
    rel = _rel(path, repo_root).replace(os.sep, "/")
    header = (
        f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n"
        f"--- /dev/null\n+++ b/{rel}\n"
    )
    if _is_noisy(rel):
        return header + "@@ generated file, contents omitted @@\n"
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            body = fh.read(NEW_FILE_BUDGET + 1)
    except OSError:
        return header + "@@ unreadable @@\n"
    if "\0" in body:
        return header + "@@ binary, contents omitted @@\n"
    truncated = len(body) > NEW_FILE_BUDGET
    lines = body[:NEW_FILE_BUDGET].splitlines()
    out = header + f"@@ -0,0 +1,{len(lines)} @@\n"
    out += "".join("+" + line + "\n" for line in lines)
    return out + ("+... [truncated]\n" if truncated else "")


def collect_file_summary(repo_root: str, targets: Sequence[str], staged: bool) -> str:
    scope = _diff_scope(targets)
    base = ["git", "diff", "--numstat", "--no-color", "-M"]
    base += ["--cached"] if staged else ["HEAD"]
    result = run([*base, *scope], repo_root)

    rows = []
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                added, deleted, path = parts[0], parts[1], parts[-1]
                mark = "binary" if added == "-" else f"+{added} -{deleted}"
                rows.append(f"  {mark:<14} {path}")

    if not staged:
        for path in _untracked(repo_root, targets):
            rows.append(f"  {'new file':<14} {_rel(path, repo_root)}")

    return "\n".join(rows)


def collect_diff(repo_root: str, targets: Sequence[str], staged: bool) -> str:
    scope = _diff_scope(targets)
    base = ["git", "diff", "--no-color", "-M"]
    base += ["--cached"] if staged else ["HEAD"]
    result = run([*base, *scope], repo_root)
    text = result.stdout if result.returncode == 0 else ""

    if not staged:
        for path in _untracked(repo_root, targets):
            text += _synth_new_file(path, repo_root)
    return text


def trim_diff(text: str, budget: int = DIFF_BUDGET) -> str:
    if not text.strip():
        return ""

    chunks = [c for c in re.split(r"(?m)^(?=diff --git )", text) if c.strip()]
    if not chunks:
        return text[:budget]

    cleaned = []
    for chunk in chunks:
        match = re.match(r"diff --git a/(\S+) b/(\S+)", chunk)
        name = match.group(2) if match else ""
        if name and _is_noisy(name):
            head = chunk.split("\n", 1)[0]
            cleaned.append(
                f"{head}\n@@ generated file, {chunk.count(chr(10))} diff lines omitted @@\n"
            )
        else:
            cleaned.append(chunk)

    if sum(len(c) for c in cleaned) <= budget:
        return "".join(cleaned)

    share = max(PER_FILE_FLOOR, budget // len(cleaned))
    out = []
    for chunk in cleaned:
        if len(chunk) <= share:
            out.append(chunk)
        else:
            dropped = len(chunk) - share
            out.append(chunk[:share] + f"\n... [{dropped} more chars of this file] ...\n")
    joined = "".join(out)
    hard = budget * 2
    return joined if len(joined) <= hard else joined[:hard] + "\n... [truncated] ...\n"


def _clean_prompt_text(text: str) -> str:
    text = re.sub(r"(?s)<system-reminder>.*?</system-reminder>", "", text)
    text = re.sub(r"(?s)<local-command-[a-z]+>.*?</local-command-[a-z]+>", "", text)
    text = re.sub(r"(?s)<command-(?:name|message|args)>.*?</command-\w+>", "", text)
    text = re.sub(r"(?s)<local-command-caveat>.*?</local-command-caveat>", "", text)
    return text.strip()


def _truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + " ..."


def collect_session_context(transcript_path: str, repo_root: str, budget: int = CONTEXT_BUDGET) -> str:
    if not transcript_path or not os.path.isfile(transcript_path):
        return ""

    events: list[str] = []
    try:
        for record in _iter_transcript(transcript_path):
            rtype = record.get("type")
            if rtype not in ("user", "assistant") or record.get("isMeta"):
                continue

            message = record.get("message")
            content = message.get("content") if isinstance(message, dict) else None

            if rtype == "user":
                if isinstance(content, str):
                    text = _clean_prompt_text(content)
                elif isinstance(content, list):
                    text = _clean_prompt_text(
                        "\n".join(
                            b.get("text", "")
                            for b in content
                            if isinstance(b, dict) and b.get("type") == "text"
                        )
                    )
                else:
                    continue
                if not text:
                    continue

                prior = COMMIT_PATTERN.search(text)
                if prior:
                    flags, msg = split_flags(prior.group(1) or "")
                    if not flags.dry:
                        events.append(
                            f"=== ALREADY COMMITTED UP TO HERE: {msg or '(generated)'} ==="
                        )
                    continue
                events.append("USER: " + _truncate(text, 900))
                continue

            for block in _content_blocks(record):
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    text = _clean_prompt_text(block.get("text", ""))
                    if text:
                        events.append("ASSISTANT: " + _truncate(text, 260))
                    continue
                if btype != "tool_use":
                    continue

                name = block.get("name", "")
                tool_input = block.get("input")
                if not isinstance(tool_input, dict):
                    continue

                if name in WRITE_TOOLS:
                    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
                    if isinstance(raw, str) and raw.strip():
                        events.append(f"TOOL {name}: {_rel(raw, repo_root)}")
                elif name == "Bash":
                    command = _truncate(tool_input.get("command", ""), 160)
                    note = tool_input.get("description", "")
                    events.append(
                        f"TOOL Bash: {command}" + (f"  ({note})" if note else "")
                    )
                elif name in ("Task", "Agent"):
                    events.append(
                        "TOOL Agent: " + _truncate(tool_input.get("description", ""), 120)
                    )
    except OSError:
        return ""

    collapsed: list[list[Any]] = []
    for event in events:
        if collapsed and collapsed[-1][0] == event:
            collapsed[-1][1] += 1
        else:
            collapsed.append([event, 1])
    lines = [e if n == 1 else f"{e}  (x{n})" for e, n in collapsed]

    return redact(_budget_events(lines, budget))


def _budget_events(lines: list[str], budget: int = CONTEXT_BUDGET) -> str:
    def is_intent(line: str) -> bool:
        return line.startswith("USER:") or line.startswith("===")

    kept: list[str | None] = [None] * len(lines)
    used = 0

    for i, line in enumerate(lines):
        if is_intent(line):
            kept[i] = line
            used += len(line) + 1

    for i, line in enumerate(lines):
        if used <= budget:
            break
        if kept[i] is not None:
            kept[i] = None
            used -= len(line) + 1

    for i in range(len(lines) - 1, -1, -1):
        if kept[i] is not None:
            continue
        if used + len(lines[i]) + 1 > budget:
            continue
        kept[i] = lines[i]
        used += len(lines[i]) + 1

    out: list[str] = []
    gap = 0
    for item in kept:
        if item is None:
            gap += 1
            continue
        if gap:
            out.append(f"...[{gap} event(s) omitted]...")
            gap = 0
        out.append(item)
    if gap:
        out.append(f"...[{gap} event(s) omitted]...")
    return "\n".join(out)


SYSTEM_INSTRUCTION = """\
You write git commit messages. You are given the exact diff that is about to \
be committed, a summary of the files it touches, the recent commit log of the \
repository, and a narrative of the coding session that produced the change.

The diff is ground truth. Describe only what it actually shows. If the session \
narrative suggests work that is not in the diff, ignore it -- that work is not \
part of this commit. Never invent a rationale you cannot see evidence for.

The session narrative may contain '=== ALREADY COMMITTED UP TO HERE ===' \
markers. Work above the last marker is already committed; treat it as \
background only and describe only what came after it.

Match the conventions of the recent commit log. If it uses Conventional \
Commits (`feat:`, `fix:`, `refactor:`, `docs:`, `chore:`, `test:`, with or \
without a scope), use that form. If it does not, follow whatever style is \
there instead. When the log is empty or inconsistent, default to Conventional \
Commits.

Subject line rules:
- imperative mood ("add", not "added" or "adds")
- at most 72 characters, no trailing period
- concrete and specific; never "update code", "various fixes", or \
"improve quality"

Body rules:
- explain WHY the change was made and any non-obvious decision or trade-off
- do not restate the diff line by line; the reader can read the diff
- hard-wrap at about 72 columns, using '- ' bullets when there are several \
distinct points
- leave the body empty for a genuinely small, self-explanatory change
- never mention Claude, AI, an assistant, or this tool

Output plain text only: no markdown fences, no headings, no quotes around \
the subject."""


def _listed_tpm_limit(name: str) -> int:
    name = name.strip().lower()
    if name.startswith("models/"):
        name = name[len("models/"):]
    if name in MODEL_TPM_LIMITS:
        return MODEL_TPM_LIMITS[name]

    best = ""
    for known in MODEL_TPM_LIMITS:
        if name.startswith(known) and len(known) > len(best):
            best = known
    return MODEL_TPM_LIMITS[best] if best else DEFAULT_TPM_LIMIT


def model_tpm_limit(model: str | None = None) -> int:
    override = (os.environ.get("COMMIT_AI_TPM_LIMIT") or "").strip()
    if override:
        try:
            value = int(override)
        except ValueError:
            value = 0
        if value > 0:
            return value

    return _listed_tpm_limit(model or AI_MODEL)


def prompt_budget(model: str | None = None) -> PromptBudget:
    tpm = model_tpm_limit(model)
    usable_tokens = int(tpm * (1.0 - TPM_SAFETY_FRACTION)) - OVERHEAD_TOKENS
    total = max(0, int(usable_tokens * CHARS_PER_TOKEN))

    diff, context = DIFF_BUDGET, CONTEXT_BUDGET
    if diff + context + FIXED_SECTION_CHARS > total:
        room = max(0, total - FIXED_SECTION_CHARS)
        share = DIFF_BUDGET + CONTEXT_BUDGET
        diff = max(MIN_DIFF_BUDGET, room * DIFF_BUDGET // share)
        context = max(MIN_CONTEXT_BUDGET, room * CONTEXT_BUDGET // share)

    return PromptBudget(
        total=total, diff=diff, context=context, tpm=tpm, model=model or AI_MODEL
    )


def _build_prompt(
    repo_root: str,
    targets: Sequence[str],
    staged: bool,
    transcript_path: str,
    guidance: str,
    session_context: str | None = None,
) -> tuple[str, dict[str, Any]]:
    budget = prompt_budget()
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root).stdout.strip()
    log_result = run(
        ["git", "log", f"-n{LOG_SAMPLE}", "--format=%s", "--no-merges"], repo_root
    )
    log = "\n".join(
        _truncate(line, 120) for line in log_result.stdout.splitlines() if line.strip()
    )

    summary = collect_file_summary(repo_root, targets, staged)
    raw_diff = collect_diff(repo_root, targets, staged)
    diff = trim_diff(raw_diff, budget.diff)
    context = (collect_session_context(transcript_path, repo_root, budget.context)
               if session_context is None else redact(_budget_events(session_context.splitlines(), budget.context)))

    sections = []
    if guidance:
        sections.append(
            "USER GUIDANCE (follow this; it overrides your own emphasis):\n"
            + guidance
        )
    sections.append(f"BRANCH: {branch or '(unknown)'}")
    sections.append(
        "RECENT COMMIT SUBJECTS (match this style):\n" + (log or "  (no commits yet)")
    )
    sections.append("FILES IN THIS COMMIT:\n" + (summary or "  (none reported)"))
    sections.append(
        "SESSION NARRATIVE (why the change was made):\n"
        + (context or "  (no transcript available)")
    )
    sections.append("DIFF TO BE COMMITTED:\n" + (diff or "  (empty)"))

    text = "\n\n".join(sections)

    truncated = 0
    if budget.total and len(text) > budget.total:
        truncated = len(text) - budget.total
        marker = f"\n\n... [{truncated} chars omitted to fit the token limit] ..."
        text = text[: max(0, budget.total - len(marker))] + marker

    stats = {
        "diff_chars": len(raw_diff),
        "diff_sent": len(diff),
        "context_chars": len(context),
        "files": len([r for r in summary.splitlines() if r.strip()]),
        "prompt_chars": len(text),
        "prompt_tokens_est": estimate_tokens(text) + OVERHEAD_TOKENS,
        "tpm_limit": budget.tpm,
        "hard_truncated": truncated,
    }
    return text, stats


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def _response_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "reasoning": {
                "type": "STRING",
                "description": (
                    "Brief: what does this diff actually change, and why? "
                    "Note the commit style used by the recent log."
                ),
            },
            "subject": {
                "type": "STRING",
                "description": "The subject line. Imperative, <=72 chars, no trailing period.",
            },
            "body": {
                "type": "STRING",
                "description": (
                    "Body explaining why, wrapped at ~72 columns. "
                    "Empty string for a small self-explanatory change."
                ),
            },
        },
        "required": ["reasoning", "subject"],
        "propertyOrdering": ["reasoning", "subject", "body"],
    }


def _gemini_error_message(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", errors="replace")
            payload = json.loads(body)
            message = payload.get("error", {}).get("message")
            if message:
                return f"HTTP {exc.code}: {message}"
        except (OSError, ValueError, AttributeError):
            pass
        return f"HTTP {exc.code}: {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return str(exc)


def _gemini_response_text(response: dict[str, Any]) -> tuple[str | None, str]:
    candidates = response.get("candidates") or []
    if not isinstance(candidates, list) or not candidates:
        return None, ""
    if not isinstance(candidates[0], dict):
        return None, ""
    candidate = candidates[0]
    content = candidate.get("content")
    parts = (content.get("parts") or []) if isinstance(content, dict) else []
    text = "".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    )
    return text or None, candidate.get("finishReason") or ""


def generate_commit_message(
    repo_root: str,
    targets: Sequence[str],
    staged: bool,
    transcript_path: str,
    guidance: str,
    session_context: str | None = None,
) -> AiMessage:
    api_key, _ = find_api_key(repo_root)
    if not api_key:
        raise AiError(key_setup_help(repo_root))

    free_models = sorted(m for m, tpm in MODEL_TPM_LIMITS.items() if tpm > 0)
    if _listed_tpm_limit(AI_MODEL) <= 0:
        raise AiError(
            f"'{AI_MODEL}' has no Google free-tier quota (0 requests per day) "
            f"-- only a paid-tier API key can use it.\n"
            f"Switch to a free-tier model, e.g.:\n"
            f"    setx COMMIT_AI_MODEL \"{AI_MODEL_DEFAULT}\"   (Windows, new shells only)\n"
            f"    export COMMIT_AI_MODEL={AI_MODEL_DEFAULT}     (bash/zsh)\n"
            f"All free-tier models: {', '.join(free_models)}\n"
            f"(On a paid key, also set COMMIT_AI_TPM_LIMIT to your tier's "
            f"limit so the prompt is sized for it.)"
        )

    prompt, stats = _build_prompt(
        repo_root, targets, staged, transcript_path, guidance, session_context
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _response_schema(),
            "temperature": 0.3,
        },
    }
    model = urllib.parse.quote(AI_MODEL, safe="")
    request = urllib.request.Request(
        f"{GEMINI_BASE_URL}/v1beta/models/{model}:generateContent",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=AI_TIMEOUT_SECONDS) as raw:
            response = json.loads(raw.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AiError(
            f"Gemini call failed ({AI_MODEL}): {_gemini_error_message(exc)}"
        )
    except ValueError as exc:
        raise AiError(f"Gemini returned an invalid response ({AI_MODEL}): {exc}")

    if not isinstance(response, dict):
        raise AiError(f"Gemini returned an invalid response ({AI_MODEL}).")

    text, finish_reason = _gemini_response_text(response)
    if not text:
        reason = f" (finish_reason={finish_reason})" if finish_reason else ""
        raise AiError(f"Gemini returned no message{reason}.")

    try:
        parsed = json.loads(text)
    except ValueError:
        raise AiError(f"Gemini returned unparseable output:\n{text[:400]}")
    if not isinstance(parsed, dict):
        raise AiError(f"Gemini returned an unexpected JSON value:\n{text[:400]}")

    subject_value = parsed.get("subject")
    subject = _clean_line(subject_value) if isinstance(subject_value, str) else ""
    if not subject:
        raise AiError("Gemini returned an empty subject line.")

    body = parsed.get("body") or ""
    reasoning = parsed.get("reasoning") or ""
    if not isinstance(body, str) or not isinstance(reasoning, str):
        raise AiError("Gemini returned invalid commit message fields.")

    return AiMessage(
        subject=subject,
        body=body.strip(),
        reasoning=reasoning.strip(),
        model=AI_MODEL,
        source=stats,
    )


def _clean_line(subject: str) -> str:
    subject = subject.strip().strip("`").strip()
    subject = re.sub(r"^(?:subject|commit message)\s*:\s*", "", subject, flags=re.I)
    if len(subject) > 1 and subject[0] == subject[-1] and subject[0] in "\"'":
        subject = subject[1:-1].strip()
    return subject.splitlines()[0].strip() if subject else ""


def build_dry_run_report(
    message: str,
    session_id: str,
    transcript_path: str,
    repo_root: str,
    scan: WriteScan | None,
    flags: Flags,
    session_context: str | None = None,
) -> str:
    out = ["Dry run -- nothing was staged or committed.", ""]
    if message and not flags.use_ai:
        out.append(f"Message: {message}")
        out.append("")

    targets: list[str] = []

    if scan is None or scan.unresolved or not scan.paths:
        out.append("Commit stopped: no complete verified file set. Review and commit manually.")
        if scan:
            out.extend("  " + command for command in scan.unresolved)
            out.extend("  Known path: " + _rel(path, repo_root) for path in scan.paths)
        return "\n".join(out)
    if scan.ignored:
        out.append("Skipped -- gitignored:")
        out.extend("  " + _rel(path, repo_root) for path in scan.ignored)
    if scan.failed_paths:
        out.append("Skipped -- tool call failed:")
        out.extend("  " + _rel(path, repo_root) for path in scan.failed_paths)
    if scan.outside:
        out.append("Skipped -- outside this repo:")
        out.extend("  " + path for path in scan.outside)
    present, deletions, unmatched = resolve_stage_set(scan.paths, repo_root)

    if unmatched:
        out.append("")
        out.append(
            f"Skipped -- no longer exist ({len(unmatched)}):"
        )
        out += [f"  {_rel(p, repo_root)}" for p in unmatched]

    targets = present + deletions
    out.append("")
    out.append(f"Would stage ({len(targets)}):")
    for p in present:
        out.append(f"  {_rel(p, repo_root)}")
    for p in deletions:
        out.append(f"  {_rel(p, repo_root)}  [deletion]")

    merging = in_merge(repo_root)
    others = staged_elsewhere(targets, repo_root) if targets else []
    if others:
        out.append("")
        if merging:
            out.append(f"Already staged ({len(others)}) -- WILL BE COMMITTED:")
            out += [f"  {p}" for p in others]
            out.append("  (mid-merge: git requires committing all staged changes)")
        else:
            out.append(f"Already staged ({len(others)}) -- would be left alone:")
            out += [f"  {p}" for p in others]

    status_args = ["git", "status", "--porcelain"]
    if targets:
        status_args += ["--", *targets]
    pending_raw = run(status_args, repo_root).stdout
    pending = pending_raw.strip()

    if targets:
        out.append("")
        if pending:
            out.append("Changes to commit:")
            out.append(pending_raw.rstrip("\n"))
        else:
            out.append("No changes to commit -- files match HEAD.")
            out.append("A real /commit would exit with 'nothing to commit'.")

    if not flags.use_ai:
        return "\n".join(out)
    out.append("")
    out.append("=" * 68)

    if not pending:
        out.append("No changes to commit -- --ai not called.")
        return "\n".join(out)

    try:
        ai = generate_commit_message(repo_root, targets, False, transcript_path, message, session_context)
    except AiError as exc:
        out.append("Failed to generate commit message:")
        out.append("")
        out.append(str(exc))
        return "\n".join(out)

    stats = ai.source
    out.append("")
    out.append(
        f"Prompt sent to {ai.model}: ~{stats['prompt_tokens_est']} tokens "
        f"(limit {stats['tpm_limit']}/min), {stats['diff_sent']} of "
        f"{stats['diff_chars']} diff chars"
        + (", hard-truncated" if stats["hard_truncated"] else "")
    )

    if ai.reasoning:
        out.append("")
        out.append("Generated reasoning: " + _truncate(ai.reasoning, 500))
    out.append("")
    out.append("Generated commit message:")
    out.append("-" * 68)
    out.append(ai.subject)
    if ai.body:
        out.append("")
        out.append(ai.body)
    out.append("-" * 68)
    out.append("")
    out.append("To use this message: /commit <copy message above>")
    return "\n".join(out)


def cli_main(argv: list[str]) -> None:
    args = {"--transcript": "", "--cwd": os.getcwd(), "--message": ""}
    use_ai = False
    key = None
    for token in argv:
        if token in args:
            key = token
        elif token in DRY_FLAGS:
            continue
        elif token in AI_FLAGS:
            use_ai = True
        elif key:
            args[key] = token
            key = None
        else:
            sys.stderr.write(f"unexpected argument: {token}\n")
            sys.exit(64)

    cwd = args["--cwd"]
    toplevel = run(["git", "rev-parse", "--show-toplevel"], cwd)
    repo_root = (
        os.path.normpath(toplevel.stdout.strip())
        if toplevel.returncode == 0 and toplevel.stdout.strip()
        else cwd
    )

    message = args["--message"] or ("" if use_ai else "(dry run)")
    scan = _scan_writes(args["--transcript"], repo_root)
    print(
        build_dry_run_report(
            message, "(cli)", args["--transcript"], repo_root, scan,
            Flags(dry=True, use_ai=use_ai),
        )
    )
    sys.exit(0)


def _force_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError, OSError):
                pass

CLAUDE = "claude"
CHATGPT = "chatgpt"
PI = "pi"

PROVIDER = CLAUDE
HOOK_EVENT = "UserPromptSubmit"

PRODUCT = {CLAUDE: "Claude Code", CHATGPT: "ChatGPT", PI: "Pi"}
AUTHOR = {CLAUDE: "Claude", CHATGPT: "ChatGPT", PI: "Pi"}

USAGE = (
    "Usage: /commit [--dry] [--ai] <message>\n"
    "  --ai      generate the message from the staged diff "
    "(makes <message> optional)\n"
    "            any text after --ai becomes steering guidance\n"
    "  --dry show what would happen, change nothing"
)


def provider_from_argv(argv: list[str]) -> tuple[str, list[str]]:
    provider, rest = CLAUDE, []
    for token in argv:
        if token in ("--" + CLAUDE, "--" + CHATGPT):
            provider = token[2:]
        else:
            rest.append(token)
    return provider, rest


def set_provider(provider: str) -> None:
    global PROVIDER
    PROVIDER = provider



def commit(
    payload: dict[str, Any],
    repo_root: str,
    scan: "WriteScan | None",
    transcript: str,
    flags: "Flags",
    message: str,
    cleanup: Callable[[], None] | None = None,
    session_context: str | None = None,
    before_commit: Callable[[], None] | None = None,
    after_stage: Callable[[], None] | None = None,
    report: Callable[[str], None] | None = None,
) -> None:
    finish = report or globals()["finish"]
    session_id = str(payload.get("session_id") or "unknown")
    author = AUTHOR[PROVIDER]

    if not scan or scan.unresolved or not scan.paths:
        finish("Commit stopped: no complete verified file set. Review and commit manually; nothing was staged or committed.")
        return

    if flags.dry:
        finish(
            build_dry_run_report(
                message, session_id, transcript, repo_root, scan, flags, session_context
            )
        )

    changed = changed_paths(scan)
    if changed:
        add_result, targets = stage_paths(changed, repo_root)
        if add_result is None:
            finish(
                f"{author} edited files this session, but none of them still "
                "exist or are tracked -- nothing to stage."
            )
    else:
        finish("Commit stopped: no verified file set. Nothing was staged or committed.")
        return

    if add_result.returncode != 0:
        finish(f"git add failed:\n{add_result.stderr}")
    if after_stage is not None:
        after_stage()

    scope = ["--", *targets]
    staged = run(["git", "diff", "--cached", "--name-only", *scope], repo_root)
    if not staged.stdout.strip():
        finish("Nothing to commit -- working tree matches HEAD.")

    body = ""
    if flags.use_ai:
        try:
            ai = generate_commit_message(
                repo_root, targets if scope else [], True, transcript, message, session_context
            )
        except AiError as exc:
            finish(
                f"{exc}\n\n"
                f"{len(staged.stdout.strip().splitlines())} file(s) are still staged -- "
                "nothing was committed.\nRerun with an explicit message: /commit <message>"
            )
        message, body = ai.subject, ai.body

    if before_commit is not None:
        before_commit()
    commit_args = ["git", "commit", "-m", message]
    if body:
        commit_args += ["-m", body]
    commit_args += ["-m", f"{author}-session: {session_id}", *scope]
    result = run(commit_args, repo_root)
    if result.returncode != 0:
        finish(f"git commit failed:\n{result.stderr}")

    sha = run(["git", "rev-parse", "--short", "HEAD"], repo_root).stdout.strip()
    count = len(staged.stdout.strip().splitlines())
    held_back = len(staged_elsewhere(targets, repo_root)) if scope else 0
    suffix = f", {held_back} left staged" if held_back else ""
    if cleanup is not None:
        cleanup()
    finish(f"Committed {sha} ({count} file(s){suffix}): {message}")


def parse_invocation(prompt: str) -> "tuple[Flags, str] | None":
    match = COMMIT_PATTERN.search(prompt)
    if not match:
        return None
    flags, message = split_flags(match.group(1) or "")
    if not message and not flags.use_ai and not flags.dry:
        finish(USAGE)
    return flags, message



def claude_main(payload: dict[str, Any]) -> None:
    chatgpt_main(payload)



def _repo_root(cwd: str) -> str | None:
    result = run(["git", "rev-parse", "--show-toplevel"], cwd)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return os.path.normpath(result.stdout.strip())


def _token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:24]


def _session_dir(repo_root: str, session_id: str) -> Path:
    state = Path(os.environ.get("HARNESS_STATE_DIR") or Path.home() / ".harness").expanduser()
    checkout = os.path.normcase(str(Path(repo_root).resolve()))
    return state.resolve() / "runtime" / "commit" / "v2" / _token(checkout) / PROVIDER / _token(session_id)


def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _event_path(root: Path, category: str, identity: str) -> Path:
    stamp = f"{time.time_ns():020d}-{os.getpid()}-{_token(identity)}.json"
    return root / category / stamp


def _ownership():
    from commit_ownership import Ownership
    return Ownership(SimpleNamespace(**globals()))


def _hook_request(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("tool_input") or {}
    name = payload.get("tool_name")
    request = {"cwd": str(payload.get("cwd") or "."), "tool": "patch", "targets": []}
    if name in {"Bash", "PowerShell", "powershell"}:
        request.update(tool="powershell" if name != "Bash" else "bash", command=data.get("command", ""))
    elif name in WRITE_TOOLS:
        path = data.get("file_path") or data.get("notebook_path")
        if path:
            request.update(tool="write" if name == "Write" else "edit", path=_abs(path, request["cwd"]))
            if name == "Write" and isinstance(data.get("content"), str):
                request["expectedDigest"] = hashlib.sha256(data["content"].encode("utf-8")).hexdigest()
    elif name == "apply_patch":
        patch = data.get("command", "")
        targets = re.findall(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): ([^\r\n]+)", patch, re.M)
        request["targets"] = [_abs(p, request["cwd"]) for p in targets]
    return request


def _ownership_records(root: Path) -> list[dict[str, Any]]:
    records = []
    for path in sorted((root / "events").glob("*.json")):
        event = _read_json(path)
        if not event or not isinstance(event.get("receipts"), list):
            raise ValueError("Commit ownership evidence is unreadable")
        records.extend(event["receipts"])
    return records


@contextmanager
def _session_lock(root: Path, *, timeout: float = 10.0):
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root / "ownership.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, "r+b") as handle:
        if os.name == "nt":
            import msvcrt

            def acquire():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

        deadline = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError("Commit ownership is busy; retry after the active hook finishes") from exc
                time.sleep(0.05)
        try:
            yield
        finally:
            release()


def _record_pre(payload: dict[str, Any], repo_root: str, root: Path) -> None:
    identity = payload.get("tool_use_id")
    if not identity:
        raise ValueError("Commit attribution requires a tool-call ID")
    request = _hook_request({**payload, "cwd": payload.get("cwd") or repo_root})
    pending = list((root / "pending").glob("*.json"))
    for path in pending:
        data = _read_json(path)
        if data:
            data["overlap"] = True
            _atomic_json(path, data)
    _atomic_json(root / "pending" / f"{_token(str(identity))}.json", {
        "request": {key: value for key, value in request.items() if key != "command"},
        "snapshot": _ownership().snapshot(request, repo_root),
        "overlap": bool(pending),
    })


def _record_post(payload: dict[str, Any], repo_root: str, root: Path) -> None:
    identity = str(payload.get("tool_use_id") or "unknown")
    pending = root / "pending" / f"{_token(identity)}.json"
    before = _read_json(pending) or {}
    request = _hook_request({**payload, "cwd": payload.get("cwd") or repo_root})
    mismatched = bool(before) and before.get("request") != {
        key: value for key, value in request.items() if key != "command"}
    response = payload.get("tool_response")
    failed = payload.get("hook_event_name") == "PostToolUseFailure"
    if isinstance(response, dict):
        failed = failed or bool(response.get("is_error") or response.get("isError")) or response.get("exit_code", 0) != 0
    if isinstance(response, str):
        exit_code = re.search(r"(?:Process exited with code|Exit code:)\s*(\d+)", response)
        failed = failed or bool(exit_code and int(exit_code[1]))
    request.update(before=before.get("snapshot"), overlap=before.get("overlap", False) or mismatched,
                   isError=failed, receipts=_ownership_records(root))
    result = _ownership().observe(request, repo_root)
    _atomic_json(_event_path(root, "events", identity), {"at": time.time_ns(), **result})
    pending.unlink(missing_ok=True)


def _record_prompt(payload: dict[str, Any], root: Path) -> None:
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return
    identity = str(payload.get("turn_id") or time.time_ns())
    _atomic_json(
        _event_path(root, "prompts", identity),
        {"at": time.time_ns(), "prompt": prompt},
    )


def _records(root: Path, category: str) -> list[dict[str, Any]]:
    directory = root / category
    if not directory.is_dir():
        return []
    out = [data for path in directory.glob("*.json") if (data := _read_json(path))]
    return sorted(out, key=lambda item: int(item.get("at") or 0))


def _handle_commit(
    payload: dict[str, Any], repo_root: str, root: Path, flags: "Flags", message: str
) -> None:
    if any((root / "pending").glob("*.json")):
        finish("Commit stopped: unfinished or unobserved tool calls. Review and commit manually.")
        return
    context = ""
    if flags.use_ai:
        if PROVIDER == CLAUDE:
            context = collect_session_context(str(payload.get("transcript_path") or ""), repo_root)
        else:
            context = "\n".join("USER: " + _truncate(_clean_prompt_text(e["prompt"]), 900)
                                for e in _records(root, "prompts")[-64:])
    args = ("--dry " if flags.dry else "") + ("--ai " if flags.use_ai else "") + message
    result = _ownership().perform_commit({"args": args, "sessionId": payload.get("session_id", "unknown"),
        "receipts": _ownership_records(root), "sessionContext": context}, repo_root)
    if result.get("receipts"):
        _atomic_json(_event_path(root, "events", "commit"), {"at": time.time_ns(), "receipts": result["receipts"]})
    finish(result["message"])


def chatgpt_main(payload: dict[str, Any]) -> None:
    cwd = str(payload.get("cwd") or ".")
    event = payload.get("hook_event_name")
    if event == "UserPromptSubmit":
        invocation = parse_invocation(str(payload.get("prompt") or ""))
        if invocation is not None:
            repo_root = _repo_root(cwd)
            if repo_root is None:
                finish("Not a git repository -- nothing to commit.")
            if not payload.get("session_id"):
                finish("Commit stopped: session identity unavailable. Review and commit manually.")
            root = _session_dir(repo_root, str(payload.get("session_id") or "unknown"))
            with _session_lock(root):
                _handle_commit(payload, repo_root, root, *invocation)
            return

        try:
            repo_root = _repo_root(cwd)
            if repo_root is not None:
                root = _session_dir(repo_root, str(payload.get("session_id") or "unknown"))
                _record_prompt(payload, root)
        except Exception:
            pass
        allow()

    repo_root = _repo_root(cwd)
    if repo_root is None:
        allow()
    if not payload.get("session_id"):
        raise ValueError("Commit attribution requires a session identity")
    root = _session_dir(repo_root, str(payload.get("session_id") or "unknown"))
    if event == "PreToolUse":
        with _session_lock(root):
            _record_pre(payload, repo_root, root)
    elif event in {"PostToolUse", "PostToolUseFailure"}:
        with _session_lock(root):
            _record_post(payload, repo_root, root)
    allow()



def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    provider, rest = provider_from_argv(argv)
    set_provider(provider)
    _force_utf8_output()

    if rest:
        cli_main(rest)
        return

    global HOOK_EVENT
    reconfigure = getattr(sys.stdin, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="strict")
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("hook input must be a JSON object")
    HOOK_EVENT = str(payload.get("hook_event_name") or "UserPromptSubmit")
    if provider == CHATGPT:
        chatgpt_main(payload)
    else:
        claude_main(payload)


def entrypoint(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    provider, _ = provider_from_argv(argv)
    set_provider(provider)
    global HOOK_EVENT
    HOOK_EVENT = "UserPromptSubmit"
    guarded_main(PRODUCT[provider], lambda: main(argv))


if __name__ == "__main__":
    entrypoint()
