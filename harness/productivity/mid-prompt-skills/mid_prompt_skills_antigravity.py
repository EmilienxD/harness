"""Antigravity CLI PreInvocation adapter. Never rewrite a prompt or request a tool call."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from xml.sax.saxutils import quoteattr

from mid_prompt_skills_hook import INVOCATION, split_frontmatter


NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
EXPANDED = re.compile(r'<skill\s+name="([^"]+)"[^>]*>.*?</skill>', re.S)
LIMIT = 256 * 1024


def mentions(prompt: str) -> list[str]:
    """The native loader owns all leading slash commands, including chained ones."""
    leading = re.match(r"^\s*(?:/[^\s]+(?:\s+|$))*", prompt).end()
    seen = {m[1] for m in INVOCATION.finditer(prompt[:leading])}
    lines = []
    fence = None
    for line in prompt[leading:].splitlines():
        delimiter = re.match(r"^[ \t]*(`{3,}|~{3,})(.*)$", line)
        if delimiter:
            run, tail = delimiter.groups()
            if fence is None:
                fence = run
            elif run.startswith(fence) and not tail.strip():
                fence = None
        elif fence is None:
            lines.append(re.sub(r"(`+).*?\1", " ", line))
    plain = "\n".join(lines)
    seen.update(EXPANDED.findall(plain))
    plain = EXPANDED.sub(" ", plain)
    if re.search(r"<(?:skill(?:\s|>)|skill-name>|command-message>)|^Base directory for this skill:", plain, re.M):
        return []  # unknown/partial expanded representation: never scan its body
    result = []
    for match in INVOCATION.finditer(plain):
        name = match[1]
        if NAME.fullmatch(name) and name not in seen:
            result.append(name)
            seen.add(name)
    return result


def current_submission(payload: dict, prompt: str) -> int | None:
    """A fresh human transcript step, not a stale lastUserInput on a wake/resume."""
    value = payload.get("transcriptPath")
    if not isinstance(value, str) or not Path(value).is_absolute():
        return None
    path = Path(value)
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        stream.seek(max(0, end - LIMIT))
        if end > LIMIT:
            stream.readline()  # do not parse a partial record
        lines = stream.read(LIMIT).rstrip().splitlines()
    if not lines:
        return None
    record = json.loads(lines[-1])
    if not isinstance(record, dict) or record.get("type") != "USER_INPUT":
        return None
    if record.get("source", "USER") != "USER" or record.get("content") != prompt:
        return None
    step = record.get("step_index")
    return step if type(step) is int and 0 <= step < 2**63 else None


def claim(session: str, step: int) -> bool:
    """Both installed scopes and concurrent retries share one atomic per-session cursor."""
    root = Path(os.environ.get("HARNESS_STATE_DIR") or Path.home() / ".harness") / "mid-prompt-skills"
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(session.encode()).hexdigest()
    with closing(sqlite3.connect(root / "antigravity.sqlite3", timeout=2)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS cursor (session TEXT PRIMARY KEY, step INTEGER NOT NULL)")
        return db.execute(
            "INSERT INTO cursor VALUES (?, ?) ON CONFLICT(session) DO UPDATE SET step=excluded.step "
            "WHERE excluded.step > cursor.step", (key, step)
        ).rowcount == 1


def roots(payload: dict) -> list[tuple[Path, bool]]:
    """Only a dispatched *project* hook may load Markdown from that project."""
    home = Path.home().resolve()
    workspaces = payload.get("workspacePaths")
    if not isinstance(workspaces, list) or len(workspaces) > 1:
        return []
    if (home / ".gemini/config/skills.json").exists():
        return []  # cannot reproduce native manifest exclusions
    locations = [(home / ".gemini/antigravity-cli/skills", True), (home / ".gemini/skills", True)]
    hook_config = Path.cwd().resolve()  # native hook process cwd: folder containing hooks.json
    personal_config = home / ".gemini/config"
    if workspaces:
        value = workspaces[0]
        if not isinstance(value, str) or not Path(value).is_absolute():
            return []
        workspace = Path(value).resolve()
        project_config = workspace / ".agents"
        if hook_config not in (project_config, personal_config):
            return []
        if project_config.resolve() != project_config:
            return []
        local = hook_config == project_config
        # A global registration is not permission to load workspace instructions.
        # If both copies are installed, defer the whole submission to the local hook
        # so a global partial match cannot win the cursor and drop its project peer.
        if not local and (project_config / "hooks" / Path(__file__).name).exists():
            return []
        if (project_config / "skills.json").exists() or (workspace / ".gemini/config.json").exists():
            return []
        locations.append((project_config / "skills", local))
    elif hook_config != personal_config:
        return []
    return [*locations, (personal_config / "skills", True), (home / ".agents/skills", True)]


def skill(name: str, locations: list[tuple[Path, bool]]) -> tuple[Path, str] | None:
    # Google documents both CLI-only roots ahead of shared roots, but does not
    # specify a tie-break between those two. Never guess which same-name file won.
    if len(locations) >= 2 and all((root / name).exists() for root, _ in locations[:2]):
        return None
    for root, readable in locations:
        directory = root / name
        if not directory.exists():
            continue
        path = directory / "SKILL.md"
        # Older/versioned, missing, or inaccessible higher-precedence entries must not
        # silently fall through. Never follow project symlinks out to a private file.
        if (not readable or root.resolve() != root or path.resolve() != path
                or not path.is_file() or path.stat().st_size > LIMIT):
            return None
        text = path.read_text(encoding="utf-8-sig")
        fields, body = split_frontmatter(text)
        if not fields or not fields.get("description") or fields.get("name", name) != name or not body.strip():
            return None
        # The shared parser handles common scalar frontmatter, not arbitrary YAML.
        # Reject quoted/merged/duplicate top-level keys rather than missing an opt-out.
        lines = text.splitlines()
        closing_line = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), 0)
        header = lines[1:closing_line]
        keys = [line.partition(":")[0] for line in header if line and not line[0].isspace() and not line.startswith("#")]
        if not header or any(not re.fullmatch(r"[a-zA-Z][\w-]*", k) for k in keys) or len(set(keys)) != len(keys):
            return None
        if str(fields.get("disable-slash-command", "false")).lower() != "false":
            return None
        return path, body
    return None


def handle(payload: dict) -> dict:
    session = payload.get("conversationId")
    if (payload.get("hookEventName") != "PreInvocation" or type(payload.get("invocationNum")) is not int
            or payload["invocationNum"] != 0 or not isinstance(session, str) or not session
            or payload.get("rootConversationId", session) != session):
        return {}
    prompt = payload.get("lastUserInput")
    if not isinstance(prompt, str) or not (names := mentions(prompt)):
        return {}
    step = current_submission(payload, prompt)
    if step is None:
        return {}
    locations = roots(payload)
    steps = []
    for name in names:
        if resolved := skill(name, locations):
            path, body = resolved
            # Keep skill text at user authority; no hook-generated system privilege.
            steps.append({"userMessage": (
                f'<skill name="{name}" location={quoteattr(str(path))}>\n'
                f"Base directory for this skill: {path.parent}\n\n{body.strip()}\n</skill>"
            )})
    return {"injectSteps": steps} if steps and claim(session, step) else {}


if __name__ == "__main__":
    try:
        result = handle(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except (OSError, ValueError, UnicodeError, sqlite3.Error, TypeError, AttributeError, RuntimeError):
        print("Mid-prompt skill context unavailable; leaving the turn unchanged.", file=sys.stderr)
        result = {}
    print(json.dumps(result, ensure_ascii=True))
