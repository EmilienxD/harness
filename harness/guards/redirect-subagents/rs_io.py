#!/usr/bin/env python3
import json
import logging
import os
import sys
import time
from pathlib import Path

logging.basicConfig(
    level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("redirect-subagents")

JOBS_REL = Path(".claude") / "harness-redirect-subagents"

USER_CONFIG = Path.home() / ".claude" / "harness-redirect-subagents" / "subagents.json"


def root() -> Path:
    here = Path.cwd()
    for parent in [here, *here.parents]:
        if (parent / JOBS_REL / "root").is_file():
            return parent
    try:
        marker = here / JOBS_REL / "root"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(here), encoding="utf-8")
    except OSError:
        pass
    return here


def project_config() -> Path:
    return root() / JOBS_REL / "subagents.json"


def jobs_root() -> Path:
    return root() / JOBS_REL


def emit_json_output(data: dict) -> None:
    try:
        sys.stdout.buffer.write(json.dumps(data, ensure_ascii=True).encode("ascii"))
        sys.stdout.buffer.write(b"\n")
        sys.stdout.buffer.flush()
    except (AttributeError, OSError):
        print(json.dumps(data, ensure_ascii=True))
        sys.stdout.flush()


def _load_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _normalize(data: dict) -> dict:
    out = {}
    for agent, entry in data.items():
        if isinstance(entry, str) and entry:
            out[str(agent)] = {
                "command": f"claude;-p;--model;{entry};--agent;{{agent}};{{prompt}}",
                "_append_prompt": False,
            }
        elif isinstance(entry, dict):
            out[str(agent)] = dict(entry)
    return out


def load_subagents() -> dict:
    project = _normalize(_load_config(project_config()))
    for entry in project.values():
        entry.setdefault("_cwd", str(root()))

    user = _load_config(USER_CONFIG)
    if not user:
        return project
    projects = user.get("projects")
    if not isinstance(projects, list) or str(root()) not in projects:
        return project
    user_entries = _normalize(user.get("agents", {}))
    for entry in user_entries.values():
        entry.setdefault("_cwd", str(Path.home()))
    return {**user_entries, **project}


def clauder_command() -> list[str]:
    return os.environ.get("REDIRECT_SUBAGENTS_CLAUDER_BIN", "clauder").split(";")


def command_template() -> str:
    return os.environ.get(
        "REDIRECT_SUBAGENTS_BACKEND",
        "clauder run {profile} -p --model {model} --effort {effort} --system-prompt {system_prompt} --agent {agent}",
    )


def build_backend(cfg: dict) -> str:
    template = cfg.get("command") or command_template()
    return template.split(";")[0].split(" ")[0]


def clauder_available() -> bool:
    import shutil

    return shutil.which(clauder_command()[0]) is not None


def build_cmd(cfg: dict, prompt: str, agent: str | None = None) -> list[str]:
    fields = {k: v for k, v in cfg.items() if not k.startswith("_") and k != "command"}
    if agent and not cfg.get("system_prompt"):
        fields["agent"] = agent

    template = cfg.get("command") or command_template()
    _append_prompt = append_prompt(cfg)
    parts: list[str] = []

    def drop_flag_for(missing: str) -> None:
        if parts and parts[-1].startswith("-") and parts[-1] not in _VALUELESS_FLAGS:
            logger.debug("Dropping %s: its value %s is unset", parts[-1], missing)
            parts.pop()

    for word in template.split(";"):
        for w in word.split():
            for key, value in fields.items():
                w = w.replace("{" + key + "}", str(value))
            if "{prompt}" in w:
                if _append_prompt:
                    w = w.replace("{prompt}", prompt)
                else:
                    drop_flag_for("{prompt}")
                    continue
            if "{" in w or "}" in w:
                drop_flag_for(w)
                continue
            if w:
                parts.append(w)

    if "{prompt}" not in template and _append_prompt:
        parts.append(prompt)
    if parts and parts[0] == "clauder":
        parts = [*clauder_command(), *parts[1:]]
    return parts


def append_prompt(cfg: dict) -> bool:
    return bool(cfg.get("_append_prompt", build_backend(cfg) != "clauder"))


def prompt_input(cfg: dict, prompt: str) -> str | None:
    return None if append_prompt(cfg) else prompt


_VALUELESS_FLAGS = {"-p", "--print", "--verbose", "--help", "-h", "--version"}




def jobs_dir() -> Path:
    d = jobs_root()
    d.mkdir(parents=True, exist_ok=True)
    return d


def job_dir(job_id: str) -> Path:
    return jobs_dir() / job_id


def is_done(job_id: str) -> bool:
    return (job_dir(job_id) / "done").exists()


def job_result(job_id: str) -> tuple[bool, str]:
    d = job_dir(job_id)
    try:
        code = int((d / "exit_code").read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        code = -1
    stdout = (d / "stdout.log").read_text(encoding="utf-8", errors="replace").strip() if (d / "stdout.log").exists() else ""
    stderr = (d / "stderr.log").read_text(encoding="utf-8", errors="replace").strip() if (d / "stderr.log").exists() else ""
    if code == 0:
        return True, stdout
    return False, stderr or stdout or f"[subagent {job_id} exited with code {code}, no output]"


def job_meta(job_id: str) -> dict:
    return json.loads((job_dir(job_id) / "meta.json").read_text(encoding="utf-8"))


def write_meta(meta: dict) -> None:
    (job_dir(meta["job_id"]) / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def open_job_ids(session_id: str | None, done: bool | None = None) -> list[str]:
    if not session_id or not jobs_dir().is_dir():
        return []
    metas = []
    for meta_path in jobs_dir().glob("*/meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if meta.get("session_id") == session_id and not meta.get("delivered"):
            if done is None or is_done(meta["job_id"]) == done:
                metas.append(meta)
    metas.sort(key=lambda m: m.get("started_at", 0))
    return [m["job_id"] for m in metas]


def report_chunk(job_id: str) -> str:
    ok, text = job_result(job_id)
    agent = job_meta(job_id).get("agent", "?")
    label = "result" if ok else "failure"
    return f"[{agent} background subagent {job_id} {label}]\n{text}"


def deliver_report(job_ids: list[str]) -> str:
    if not job_ids:
        return ""
    chunks = []
    for job_id in job_ids:
        chunks.append(report_chunk(job_id))
        meta = job_meta(job_id)
        meta["delivered"] = True
        meta["finished_at"] = meta.get("finished_at") or time.time()
        write_meta(meta)
    logger.info("Delivering output for %d background subagent(s): %s", len(job_ids), job_ids)
    return "\n\n---\n\n".join(chunks)




def is_deferrable(cfg: dict) -> bool:
    return build_backend(cfg) == "clauder"


def defer_job(agent: str, prompt: str, session_id: str | None) -> str | None:
    import uuid

    job_id = uuid.uuid4().hex[:12]
    try:
        path = jobs_dir() / f"defer-{job_id}.json"
        path.write_text(json.dumps({
            "job_id": job_id,
            "agent": agent,
            "prompt": prompt,
            "session_id": session_id,
            "started_at": time.time(),
        }), encoding="utf-8")
    except OSError as e:
        logger.error("Could not defer subagent for later: %s", e)
        return None
    logger.info("Deferred subagent %s (job %s) — clauder not available", agent, job_id)
    return job_id


def pop_deferred(session_id: str | None) -> dict | None:
    d = jobs_root()
    if not session_id or not d.is_dir():
        return None
    paths = sorted(d.glob("defer-*.json"), key=lambda p: p.stat().st_mtime)
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if payload.get("session_id") != session_id:
            continue
        path.unlink(missing_ok=True)
        return payload
    return None


def deferred_config(agent: str) -> dict | None:
    cfg = load_subagents().get(agent)
    if cfg is None or not is_deferrable(cfg):
        return None
    return {
        "command": "claude;-p;--agent;{agent};{prompt}",
        "_append_prompt": False,
        "_cwd": cfg.get("_cwd", str(root())),
    }
