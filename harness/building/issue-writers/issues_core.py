#!/usr/bin/env python3
"""Portable GitHub issue batch drafting, validation, and resumable publication core.

Manages Git-ignored Markdown batches under `.harness/issue-drafts/<name>-<id>/`,
ensures local Git ignore via `.git/info/exclude` (never modifying tracked
`.gitignore`), validates references/labels/graph/repository offline, publishes
issues in topological order with body-limit splitting, creates and verifies
native GitHub sub-issues and blocking dependencies, and recovers safely from
interruptions or legacy flat drafts without duplicating issues.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

DRAFTS_DIR = Path(".harness/issue-drafts")
BATCH_META_FILE = ".batch.json"
STATE_DIR_VARIABLE = "HARNESS_STATE_DIR"
GH_DEADLINE: ContextVar[float | None] = ContextVar("issues_gh_deadline", default=None)

# GitHub applies the same character limit to issue bodies and comments.
GITHUB_BODY_LIMIT = 65_536
CHUNK_TARGET = 60_000

FENCE_PATTERN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
HEADING_PATTERN = re.compile(r"^\s*#{1,6}\s+\S")
PARENT_HEADING_PATTERN = re.compile(r"^\s*#{1,6}\s+parent\s*$", re.IGNORECASE)
BLOCKED_BY_HEADING_PATTERN = re.compile(r"^\s*#{1,6}\s+blocked\s+by\s*$", re.IGNORECASE)

NONE_LINE_PATTERN = re.compile(r"^(?:none|n/a)(?:\s*(?:[—–-].*|\(.*\)))?\.?$", re.IGNORECASE)
ISSUE_NUMBER_PATTERN = re.compile(r"^#?([1-9]\d*)$")
ISSUE_URL_PATTERN = re.compile(
    r"^<?https?://[^/\s]+/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/issues/(\d+)/?>?$",
    re.IGNORECASE,
)
REPO_SLUG_PATTERN = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
BATCH_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
DRAFT_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.md$")

# Legacy 2.3.14 flat-file draft format for migration and recovery.
PUBLISHING_SUFFIX = ".publishing"
_LEGACY_UUID = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
LEGACY_FILENAME_PATTERN = re.compile(
    rf"^(?P<session>{_LEGACY_UUID})\.issue-(?P<index>\d+)\.md$"
)
LEGACY_PUBLISHING_PATTERN = re.compile(
    rf"^(?P<session>{_LEGACY_UUID})\.issue-(?P<index>\d+)\.md"
    + re.escape(PUBLISHING_SUFFIX)
    + r"$"
)
LEGACY_REF_PATTERN = re.compile(rf"\b({_LEGACY_UUID})/(\d+)\b")

# Final label policy: exact GitHub labels used directly in drafts (WYSIWYG).
# No hidden alias translation, no frequency quotas, and no automatic `chrome` label.
CANONICAL_LABELS: dict[str, tuple[str, str]] = {
    "[AI]-routine-difficulty": (
        "0E8A16",
        "Low reasoning level work (renames, cleanups, missing type hints).",
    ),
    "[AI]-basic-difficulty": (
        "FBCA04",
        "Easy refactoring, missing tests, or documentation updates.",
    ),
    "[AI]-advanced-difficulty": (
        "D93F0B",
        "Multi-step work with expected outcomes, low chance of encountering "
        "bugs, straightforward UI work.",
    ),
    "[AI]-expert-difficulty": (
        "B60205",
        "Multi-step complex work: careful judgment, complex UI design, wide "
        "context, bug-prone.",
    ),
    "[AI]-afk": (
        "1D76DB",
        "Default execution mode: agent can complete without expected human participation.",
    ),
    "[AI]-hitl": (
        "5319E7",
        "Concrete expected need for human participation.",
    ),
    "[AI]-spec": (
        "7057FF",
        "A spec synthesized from conversation.",
    ),
}

DIFFICULTY_LABELS: frozenset[str] = frozenset({
    "[AI]-routine-difficulty",
    "[AI]-basic-difficulty",
    "[AI]-advanced-difficulty",
    "[AI]-expert-difficulty",
})
MODE_LABELS: frozenset[str] = frozenset({
    "[AI]-afk",
    "[AI]-hitl",
})
_CANONICAL_BY_LOWER: dict[str, str] = {name.casefold(): name for name in CANONICAL_LABELS}
_LEGACY_LABEL_ALIASES: dict[str, str] = {
    "difficulty:routine": "[AI]-routine-difficulty",
    "difficulty:basic": "[AI]-basic-difficulty",
    "difficulty:advanced": "[AI]-advanced-difficulty",
    "difficulty:expert": "[AI]-expert-difficulty",
    "mode:afk": "[AI]-afk",
    "mode:hitl": "[AI]-hitl",
    "spec": "[AI]-spec",
}

_LABEL_WORD = r"(?:\[[a-z0-9][a-z0-9-]*\]-)?[a-z0-9][a-z0-9-]*(?::[a-z0-9][a-z0-9-]*)?"
_LABEL_TOKEN = rf"{_LABEL_WORD}(?:\s+{_LABEL_WORD})*"
LABEL_TOKEN_PATTERN = re.compile(rf"^{_LABEL_TOKEN}$", re.IGNORECASE)
UNLABELLED_DECLARATION_PATTERN = re.compile(r"^(?:none|no\s+labels?)$", re.IGNORECASE)
UNPREFIXED_META_PATTERN = re.compile(
    r"^(?:labels\s*:|(?:(?:\[AI\]-[a-z0-9-]+|(?:difficulty|mode):[a-z0-9-]+)(?:\s*,\s*|$))+)",
    re.IGNORECASE,
)
_UNKNOWN_DIFFICULTY_PATTERN = re.compile(r"^\[ai\]-.+-difficulty$", re.IGNORECASE)


class IssueWorkflowError(Exception):
    """Structured user-facing error for validation, locking, or GitHub failures."""


@dataclass(frozen=True)
class IssueRef:
    """A parsed reference to either a same-batch draft file or an external GitHub issue."""

    kind: str  # "draft" | "external"
    draft_file: str | None = None
    repo: str | None = None  # None means target repository
    number: int | None = None

    def display(self, target_repo: str | None = None) -> str:
        if self.kind == "draft":
            return self.draft_file or ""
        if self.repo and target_repo and self.repo.casefold() != target_repo.casefold():
            return f"{self.repo}#{self.number}"
        return f"#{self.number}"


@dataclass
class ParsedDraft:
    filename: str
    path: Path
    title: str
    labels: list[str]
    body_without_parent: str
    parent: IssueRef | None
    blockers: list[IssueRef]
    body_draft_refs: list[str]
    content_sha256: str
    raw_bytes: bytes
    errors: list[str] = field(default_factory=list)


@dataclass
class BatchPlan:
    batch_id: str
    batch_dir: Path | None
    is_legacy: bool
    legacy_session: str | None
    repository: str | None
    batch_digest: str
    drafts: dict[str, ParsedDraft]
    order: list[str]
    already_published: dict[str, dict[str, Any]]
    in_progress: dict[str, dict[str, Any]]
    errors: list[str]
    meta: dict[str, Any]


# ---------------------------------------------------------------------------
# Out-of-repo lock store and atomic I/O
# ---------------------------------------------------------------------------


def store_dir() -> Path:
    """Where per-batch publish locks live, outside the repository."""
    configured = os.environ.get(STATE_DIR_VARIABLE)
    root = Path(configured).expanduser() if configured else Path.home() / ".harness"
    return root / "issues"


def _repo_id(root: Path) -> str:
    try:
        resolved = Path(root).resolve()
    except OSError:
        resolved = Path(root).absolute()
    return hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:16]


def batch_lock_path(root: Path, batch_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", batch_id)[:80]
    return store_dir() / f"{_repo_id(root)}-{safe_id}.lock"


@contextlib.contextmanager
def file_lock(path: Path):
    """Non-blocking OS file lock released automatically if the process exits."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = path.open("a+b", buffering=0)
    except OSError:
        yield False
        return
    with lock:
        try:
            if lock.tell() == 0:
                lock.write(b"\0")
                lock.flush()
            lock.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            lock.seek(0)
            with contextlib.suppress(OSError):
                if sys.platform == "win32":
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tmp_path = path.with_name(tmp_name)
    try:
        tmp_path.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(tmp_path, path)
    finally:
        with contextlib.suppress(OSError):
            if tmp_path.exists():
                tmp_path.unlink()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(_normalize_text(text).encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Local Git helpers (offline, never mutating tracked .gitignore)
# ---------------------------------------------------------------------------


def ensure_local_git_exclude(root: Path) -> bool:
    """Ensure `.harness/issue-drafts/` is ignored via `.git/info/exclude`."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--git-path", "info/exclude"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0 or not proc.stdout.strip():
        return False
    raw = proc.stdout.strip()
    exclude_path = Path(raw)
    if not exclude_path.is_absolute():
        exclude_path = (root / exclude_path).resolve()
    try:
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_path.read_text(encoding="utf-8") if exclude_path.is_file() else ""
    except OSError:
        return False
    entries = {
        line.strip()
        for line in existing.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    if entries & {
        ".harness/issue-drafts/",
        ".harness/issue-drafts",
        "/.harness/issue-drafts/",
        "/.harness/issue-drafts",
        ".harness/",
        "/.harness/",
    }:
        return True
    newline = "\r\n" if "\r\n" in existing else "\n"
    prefix = "" if not existing or existing.endswith(("\n", "\r")) else newline
    try:
        exclude_path.write_text(
            existing + prefix + ".harness/issue-drafts/" + newline,
            encoding="utf-8",
        )
    except OSError:
        return False
    return True


def parse_github_remote(url: str) -> str | None:
    """Parse an `owner/repo` slug from a Git remote URL without network calls."""
    cleaned = url.strip()
    if not cleaned:
        return None
    # SCP-like syntax: git@github.com:owner/repo.git
    scp = re.match(r"^(?:[^@\s]+@)?[^:\s/]+:([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$", cleaned)
    if scp:
        return f"{scp.group(1)}/{scp.group(2)}"
    # Standard URL syntax: https://github.com/owner/repo(.git) or ssh://git@host/owner/repo.git
    http = re.match(
        r"^(?:https?|ssh|git)://(?:[^@\s/]+@)?[^/\s]+/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$",
        cleaned,
    )
    if http:
        return f"{http.group(1)}/{http.group(2)}"
    return None


def detect_local_repository(root: Path) -> str | None:
    """Resolve `owner/repo` offline from the checkout's Git remotes."""
    for remote_args in (["git", "remote", "get-url", "origin"],):
        try:
            proc = subprocess.run(
                remote_args,
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = parse_github_remote(proc.stdout.strip())
                if parsed:
                    return parsed
        except (OSError, subprocess.TimeoutExpired):
            return None
    try:
        remotes = subprocess.run(
            ["git", "remote"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        names = [line.strip() for line in (remotes.stdout or "").splitlines() if line.strip()]
        if len(names) == 1:
            proc = subprocess.run(
                ["git", "remote", "get-url", names[0]],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return parse_github_remote(proc.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def validate_repo_slug(repo: str) -> str:
    cleaned = repo.strip()
    if not REPO_SLUG_PATTERN.fullmatch(cleaned):
        raise IssueWorkflowError(f"Invalid repository '{repo}'. Expected 'owner/name'.")
    owner, name = cleaned.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise IssueWorkflowError(f"Invalid repository '{repo}'. Expected 'owner/name'.")
    return cleaned


def slugify_name(name: str | None) -> str:
    if not name:
        return "batch"
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:48].strip("-")
    return slug or "batch"


# ---------------------------------------------------------------------------
# Batch lifecycle: start, list, migrate
# ---------------------------------------------------------------------------


def _load_batch_meta(batch_dir: Path) -> dict[str, Any]:
    meta_path = batch_dir / BATCH_META_FILE
    if not meta_path.is_file():
        return {
            "version": 1,
            "id": batch_dir.name,
            "name": batch_dir.name,
            "created_at": None,
            "repository": None,
            "items": {},
        }
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise IssueWorkflowError(f"Malformed batch metadata in {meta_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise IssueWorkflowError(f"Malformed batch metadata in {meta_path}: expected JSON object")
    data.setdefault("version", 1)
    data.setdefault("id", batch_dir.name)
    data.setdefault("name", batch_dir.name)
    data.setdefault("repository", None)
    if not isinstance(data.get("items"), dict):
        data["items"] = {}
    return data


def _save_batch_meta(batch_dir: Path, meta: dict[str, Any]) -> None:
    _atomic_write_json(batch_dir / BATCH_META_FILE, meta)


def start_batch(
    root: Path,
    name: str | None = None,
    repo: str | None = None,
) -> dict[str, Any]:
    """Create a new portable Git-ignored draft batch directory."""
    root = Path(root).resolve()
    target_repo = validate_repo_slug(repo) if repo else detect_local_repository(root)
    drafts_root = root / DRAFTS_DIR
    drafts_root.mkdir(parents=True, exist_ok=True)
    git_excluded = ensure_local_git_exclude(root)

    slug = slugify_name(name)
    batch_id = f"{slug}-{uuid.uuid4().hex[:8]}"
    batch_dir = drafts_root / batch_id
    while batch_dir.exists():
        batch_id = f"{slug}-{uuid.uuid4().hex[:8]}"
        batch_dir = drafts_root / batch_id
    batch_dir.mkdir(parents=True, exist_ok=False)

    created_at = _now_iso()
    meta = {
        "version": 1,
        "id": batch_id,
        "name": slug,
        "created_at": created_at,
        "repository": target_repo,
        "items": {},
    }
    _save_batch_meta(batch_dir, meta)

    return {
        "id": batch_id,
        "name": slug,
        "path": (DRAFTS_DIR / batch_id).as_posix(),
        "absolute_path": str(batch_dir),
        "repository": target_repo,
        "created_at": created_at,
        "git_excluded": git_excluded,
    }


def _discover_legacy_groups(drafts_root: Path) -> dict[str, dict[str, list[Path]]]:
    """Discover legacy 2.3.14 flat `<uuid>.issue-<i>.md[.publishing]` files grouped by session."""
    groups: dict[str, dict[str, list[tuple[int, Path]]]] = {}
    if not drafts_root.is_dir():
        return {}
    for entry in drafts_root.iterdir():
        if not entry.is_file() or entry.is_symlink():
            continue
        match = LEGACY_FILENAME_PATTERN.match(entry.name)
        if match:
            sid = match["session"]
            groups.setdefault(sid, {"drafts": [], "publishing": []})["drafts"].append(
                (int(match["index"]), entry)
            )
            continue
        pub_match = LEGACY_PUBLISHING_PATTERN.match(entry.name)
        if pub_match:
            sid = pub_match["session"]
            groups.setdefault(sid, {"drafts": [], "publishing": []})["publishing"].append(
                (int(pub_match["index"]), entry)
            )
    result: dict[str, dict[str, list[Path]]] = {}
    for sid in sorted(groups):
        result[sid] = {
            "drafts": [p for _, p in sorted(groups[sid]["drafts"], key=lambda item: item[0])],
            "publishing": [p for _, p in sorted(groups[sid]["publishing"], key=lambda item: item[0])],
        }
    return result


def list_batches(root: Path) -> list[dict[str, Any]]:
    """List all portable batches and any legacy flat draft groups without modifying disk."""
    root = Path(root).resolve()
    drafts_root = root / DRAFTS_DIR
    if not drafts_root.is_dir():
        return []

    batches: list[dict[str, Any]] = []
    for entry in sorted(drafts_root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir():
            continue
        if entry.name.startswith("."):
            continue
        try:
            meta = _load_batch_meta(entry)
        except IssueWorkflowError:
            meta = {"id": entry.name, "name": entry.name, "repository": None, "created_at": None, "items": {}}
        md_files = sorted(
            p.name for p in entry.iterdir() if p.is_file() and p.name.endswith(".md") and not p.name.startswith(".")
        )
        items = meta.get("items") or {}
        published_count = sum(1 for item in items.values() if isinstance(item, dict) and item.get("status") == "published")
        in_progress_count = sum(
            1 for item in items.values() if isinstance(item, dict) and item.get("status") in {"creating", "created"}
        )
        batches.append({
            "id": entry.name,
            "name": meta.get("name") or entry.name,
            "path": (DRAFTS_DIR / entry.name).as_posix(),
            "repository": meta.get("repository"),
            "created_at": meta.get("created_at"),
            "draft_files": md_files,
            "draft_count": len(md_files),
            "published_count": published_count,
            "in_progress_count": in_progress_count,
            "legacy": False,
        })

    for sid, files in _discover_legacy_groups(drafts_root).items():
        legacy_id = f"legacy-{sid[:8]}"
        batches.append({
            "id": legacy_id,
            "name": legacy_id,
            "path": DRAFTS_DIR.as_posix(),
            "repository": detect_local_repository(root),
            "created_at": None,
            "draft_files": [p.name for p in files["drafts"]] + [p.name for p in files["publishing"]],
            "draft_count": len(files["drafts"]) + len(files["publishing"]),
            "published_count": 0,
            "in_progress_count": len(files["publishing"]),
            "legacy": True,
            "legacy_session": sid,
        })

    return batches


def _legacy_target_filename(index: int, title: str | None) -> str:
    slug = slugify_name(title) if title else f"issue-{index}"
    return f"{index:02d}-{slug}.md"


def migrate_legacy_session(
    root: Path,
    session_id: str | None = None,
    repo: str | None = None,
) -> list[dict[str, Any]]:
    """Migrate legacy 2.3.14 flat drafts and interrupted `.publishing` files into portable batches."""
    root = Path(root).resolve()
    drafts_root = root / DRAFTS_DIR
    groups = _discover_legacy_groups(drafts_root)
    if not groups:
        return []

    selected: list[str]
    if session_id is None:
        selected = list(groups.keys())
    else:
        matches = [
            sid
            for sid in groups
            if sid == session_id or f"legacy-{sid[:8]}" == session_id
        ]
        if not matches:
            raise IssueWorkflowError(f"Legacy draft group not found: {session_id}")
        if len(matches) > 1:
            raise IssueWorkflowError(f"Ambiguous legacy draft prefix: {session_id}")
        selected = matches

    target_repo = validate_repo_slug(repo) if repo else detect_local_repository(root)
    ensure_local_git_exclude(root)
    migrated: list[dict[str, Any]] = []

    for sid in selected:
        group = groups[sid]
        all_entries: list[tuple[int, Path, bool]] = []
        for path in group["drafts"]:
            m = LEGACY_FILENAME_PATTERN.match(path.name)
            if m:
                all_entries.append((int(m["index"]), path, False))
        for path in group["publishing"]:
            m = LEGACY_PUBLISHING_PATTERN.match(path.name)
            if m:
                all_entries.append((int(m["index"]), path, True))
        all_entries.sort(key=lambda item: item[0])

        # Build deterministic filename map before moving anything.
        index_to_name: dict[str, str] = {}
        used_names: set[str] = set()
        raw_texts: dict[Path, str] = {}
        for idx, path, _ in all_entries:
            text = path.read_text(encoding="utf-8-sig")
            raw_texts[path] = text
            title = _extract_raw_title(text)
            candidate = _legacy_target_filename(idx, title)
            if candidate in used_names:
                candidate = f"{idx:02d}-issue-{idx}.md"
            used_names.add(candidate)
            index_to_name[str(idx)] = candidate

        batch_id = f"legacy-{sid[:8]}-{uuid.uuid4().hex[:6]}"
        batch_dir = drafts_root / batch_id
        while batch_dir.exists():
            batch_id = f"legacy-{sid[:8]}-{uuid.uuid4().hex[:6]}"
            batch_dir = drafts_root / batch_id
        batch_dir.mkdir(parents=True, exist_ok=False)

        items_meta: dict[str, Any] = {}
        migrated_files: list[str] = []

        def _rewrite_legacy_refs(text: str) -> str:
            def _sub(match: re.Match) -> str:
                ref_sid, ref_idx = match.group(1), match.group(2)
                if ref_sid == sid and ref_idx in index_to_name:
                    return index_to_name[ref_idx]
                return match.group(0)

            return LEGACY_REF_PATTERN.sub(_sub, text)

        for idx, old_path, was_publishing in all_entries:
            new_name = index_to_name[str(idx)]
            rewritten = _rewrite_legacy_labels(_rewrite_legacy_refs(raw_texts[old_path]))
            dest = batch_dir / new_name
            dest.write_text(rewritten, encoding="utf-8", newline="\n")
            migrated_files.append(new_name)
            if was_publishing:
                # Preserve interrupted legacy publication state for safe reconciliation!
                parsed = _parse_draft_content(new_name, dest, rewritten.encode("utf-8"), set(used_names), {}, target_repo)
                parts = render_parts(parsed.body_without_parent) if not parsed.errors else [parsed.body_without_parent]
                items_meta[new_name] = {
                    "status": "creating",
                    "legacy_interrupted": True,
                    "title": parsed.title,
                    "body_sha256": _sha256_text(parts[0]),
                    "expected_labels": sorted(parsed.labels),
                    "parts_total": len(parts),
                    "comments_posted": 0,
                    "parent_linked": False,
                    "blockers_linked": [],
                    "create_started_at": None,
                }

        meta = {
            "version": 1,
            "id": batch_id,
            "name": f"legacy-{sid[:8]}",
            "created_at": _now_iso(),
            "repository": target_repo,
            "migrated_from_session": sid,
            "items": items_meta,
        }
        _save_batch_meta(batch_dir, meta)

        # Remove original flat files only after the migrated batch is safely persisted.
        for _, old_path, _ in all_entries:
            with contextlib.suppress(OSError):
                old_path.unlink()

        migrated.append({
            "id": batch_id,
            "path": (DRAFTS_DIR / batch_id).as_posix(),
            "repository": target_repo,
            "migrated_from_session": sid,
            "files": migrated_files,
            "interrupted_count": sum(1 for _, _, pub in all_entries if pub),
        })

    return migrated


# ---------------------------------------------------------------------------
# Draft parsing, label policy, reference parsing, and graph validation
# ---------------------------------------------------------------------------


def _rewrite_legacy_labels(text: str) -> str:
    """Translate legacy 2.3.14 shorthand tokens on the `>` label line during migration/preview."""
    lines = text.splitlines()
    title_idx: int | None = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("# ") and stripped[2:].strip():
            title_idx = i
        break
    if title_idx is None:
        return text
    idx = title_idx + 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx >= len(lines):
        return text
    first = lines[idx].strip()
    if not first.startswith(">"):
        return text
    content = first[1:].strip()
    if not content or UNLABELLED_DECLARATION_PATTERN.fullmatch(content):
        return text
    rewritten_tokens = [
        _LEGACY_LABEL_ALIASES.get(tok.strip().lower(), tok.strip())
        for tok in content.split(",")
    ]
    lines[idx] = "> " + ", ".join(rewritten_tokens)
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(lines) + suffix


def _extract_raw_title(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("# ") and stripped[2:].strip():
            return stripped[2:].strip()
        return None
    return None


def parse_labels_and_body(rest: str) -> tuple[list[str], str, list[str]]:
    """Parse label metadata per the Final Label Policy (exact GitHub labels, WYSIWYG).

    Returns (labels, remaining_body, errors).
    - Valid labelled draft: `> [AI]-basic-difficulty, [AI]-afk, custom` -> stripped.
    - Valid intentionally unlabelled draft: `> none`, `> no labels`, or no `>` line
      (without mistyped metadata syntax).
    - Malformed metadata: empty `>`, unknown `[AI]-*-difficulty` / legacy `difficulty:*` /
      `mode:*` mistakes, conflicting difficulty/mode, invalid characters/prose on `>` line,
      trailing commas, or unprefixed metadata first line -> explicit error.
    """
    lines = rest.splitlines()
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx >= len(lines):
        return [], "", []

    first = lines[idx].strip()
    if first.startswith(">"):
        content = first[1:].strip()
        if not content:
            return [], "\n".join(lines[idx + 1:]).strip(), [
                "malformed label line: empty '>' metadata declaration (use '> none' for an unlabelled draft)"
            ]
        if UNLABELLED_DECLARATION_PATTERN.fullmatch(content):
            return [], "\n".join(lines[idx + 1:]).strip(), []

        raw_tokens = content.split(",")
        labels: list[str] = []
        seen_lower: set[str] = set()
        difficulties: list[str] = []
        modes: list[str] = []
        errors: list[str] = []

        for raw in raw_tokens:
            token = raw.strip()
            if not token:
                errors.append(f"malformed label line: empty label token in '{first}'")
                continue
            if not LABEL_TOKEN_PATTERN.fullmatch(token):
                errors.append(f"malformed label token '{token}' in '{first}'")
                continue
            lower = token.casefold()
            if lower.startswith("difficulty:"):
                errors.append(
                    f"legacy difficulty shorthand '{token}' is not supported; use exact GitHub labels "
                    "([AI]-routine-difficulty, [AI]-basic-difficulty, [AI]-advanced-difficulty, or [AI]-expert-difficulty)"
                )
                continue
            if lower.startswith("mode:"):
                errors.append(
                    f"legacy mode shorthand '{token}' is not supported; use exact GitHub labels ([AI]-afk or [AI]-hitl)"
                )
                continue
            canonical = _CANONICAL_BY_LOWER.get(lower, token)
            if canonical in DIFFICULTY_LABELS:
                difficulties.append(canonical)
            elif _UNKNOWN_DIFFICULTY_PATTERN.fullmatch(canonical):
                errors.append(
                    f"unknown difficulty label '{token}' "
                    "(expected [AI]-routine-difficulty, [AI]-basic-difficulty, [AI]-advanced-difficulty, or [AI]-expert-difficulty)"
                )
                continue
            elif canonical in MODE_LABELS:
                modes.append(canonical)
            key = canonical.casefold()
            if key not in seen_lower:
                seen_lower.add(key)
                labels.append(canonical)

        if len(set(difficulties)) > 1:
            errors.append(f"conflicting difficulty labels: {', '.join(difficulties)}")
        if len(set(modes)) > 1:
            errors.append(f"conflicting mode labels: {', '.join(modes)}")
        remaining = "\n".join(lines[idx + 1:]).strip()
        return labels, remaining, errors

    if UNPREFIXED_META_PATTERN.match(first):
        return [], rest.strip(), [
            f"malformed metadata line '{first}': label declarations must start with '> '"
        ]

    # Intentionally unlabelled draft with no `>` metadata line.
    return [], rest.strip(), []


def _parse_single_ref(
    raw: str,
    batch_files: set[str],
    published_items: dict[str, dict[str, Any]],
    *,
    section: str,
) -> tuple[IssueRef | None, str | None]:
    token = raw.strip()
    if not token:
        return None, f"{section}: empty reference"

    if token.startswith("`") and token.endswith("`"):
        return None, f"{section}: remove backticks around reference '{token}'"

    url_match = ISSUE_URL_PATTERN.fullmatch(token)
    if url_match:
        owner, repo_name, num = url_match.group(1), url_match.group(2), int(url_match.group(3))
        if owner in {".", ".."} or repo_name in {".", ".."}:
            return None, f"{section}: invalid issue URL '{token}'"
        return IssueRef(kind="external", repo=f"{owner}/{repo_name}", number=num), None

    num_match = ISSUE_NUMBER_PATTERN.fullmatch(token)
    if num_match:
        return IssueRef(kind="external", repo=None, number=int(num_match.group(1))), None

    # Reject path escapes, absolute paths, subdirectories, or arbitrary URLs.
    if (
        ".." in token
        or "/" in token
        or "\\" in token
        or token.startswith("~")
        or ":" in token
    ):
        return None, f"{section}: escaping or invalid reference '{token}'"

    known_files = batch_files | set(published_items.keys())
    if token in known_files:
        return IssueRef(kind="draft", draft_file=token), None

    # Case-insensitive or stem match check to report ambiguity or helpful errors.
    ci_matches = [name for name in sorted(known_files) if name.casefold() == token.casefold()]
    if len(ci_matches) == 1:
        return IssueRef(kind="draft", draft_file=ci_matches[0]), None
    if len(ci_matches) > 1:
        return None, f"{section}: ambiguous reference '{token}' matches {', '.join(ci_matches)}"

    stem_matches = [
        name for name in sorted(known_files)
        if Path(name).stem.casefold() == token.casefold() or name.casefold().startswith(token.casefold() + "-")
    ]
    if len(stem_matches) > 1:
        return None, f"{section}: ambiguous reference '{token}' matches {', '.join(stem_matches)}"
    if len(stem_matches) == 1:
        return None, f"{section}: missing reference '{token}' (use exact filename '{stem_matches[0]}')"

    return None, f"{section}: missing or unknown reference '{token}'"


def _extract_section_lines(body: str, heading_pattern: re.Pattern[str]) -> tuple[int | None, int | None, list[str]]:
    lines = body.splitlines()
    for idx, line in enumerate(lines):
        if heading_pattern.match(line):
            end = idx + 1
            while end < len(lines) and not HEADING_PATTERN.match(lines[end]):
                end += 1
            return idx, end, lines[idx + 1:end]
    return None, None, []


def _strip_ref_comment(line: str) -> str:
    """Extract the leading reference token from a Blocked by bullet like `- 01-spec.md — schema`."""
    cleaned = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line).strip()
    if not cleaned:
        return ""
    # Split off trailing explanatory prose separated by em-dash, en-dash, or parenthetical.
    parts = re.split(r"\s+(?:[—–]|-(?=\s))|\s+\(", cleaned, maxsplit=1)
    return parts[0].strip()


def _extract_parent(
    body: str,
    batch_files: set[str],
    published_items: dict[str, dict[str, Any]],
) -> tuple[IssueRef | None, str, list[str]]:
    start, end, section_lines = _extract_section_lines(body, PARENT_HEADING_PATTERN)
    if start is None or end is None:
        return None, body, []

    non_empty = [line.strip() for line in section_lines if line.strip()]
    lines = body.splitlines()
    stripped_body = "\n".join(lines[:start] + lines[end:]).strip("\n")

    if not non_empty:
        return None, stripped_body, []
    if len(non_empty) == 1 and NONE_LINE_PATTERN.fullmatch(non_empty[0]):
        return None, stripped_body, []
    if len(non_empty) > 1:
        return None, body, ["## Parent must contain at most one parent reference"]

    candidate = re.sub(r"^\s*[-*+]\s+", "", non_empty[0]).strip()
    ref, error = _parse_single_ref(candidate, batch_files, published_items, section="## Parent")
    if error:
        return None, body, [error]
    return ref, stripped_body, []


def _extract_blockers(
    body: str,
    batch_files: set[str],
    published_items: dict[str, dict[str, Any]],
) -> tuple[list[IssueRef], list[str]]:
    start, _, section_lines = _extract_section_lines(body, BLOCKED_BY_HEADING_PATTERN)
    if start is None:
        return [], []

    blockers: list[IssueRef] = []
    seen: set[IssueRef] = set()
    errors: list[str] = []

    for raw_line in section_lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        without_bullet = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", stripped).strip()
        if NONE_LINE_PATTERN.fullmatch(without_bullet):
            continue
        # Support comma-separated references on a single line as well as one per line.
        candidate_part = _strip_ref_comment(stripped)
        for piece in candidate_part.split(","):
            token = piece.strip()
            if not token or NONE_LINE_PATTERN.fullmatch(token):
                continue
            ref, error = _parse_single_ref(token, batch_files, published_items, section="## Blocked by")
            if error:
                errors.append(error)
                continue
            if ref is not None and ref not in seen:
                seen.add(ref)
                blockers.append(ref)

    return blockers, errors


def _iter_non_code_segments(text: str):
    """Yield (is_code, segment) chunks preserving fenced blocks and inline code spans."""
    lines = text.splitlines(keepends=True)
    active_fence: tuple[str, int] | None = None
    buf: list[str] = []

    def _flush_plain(plain: str):
        # Split inline code spans `...`
        pos = 0
        for match in re.finditer(r"(`+)([^`\n]+?)\1", plain):
            if match.start() > pos:
                yield False, plain[pos:match.start()]
            yield True, match.group(0)
            pos = match.end()
        if pos < len(plain):
            yield False, plain[pos:]

    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        fence = FENCE_PATTERN.match(line)
        if fence:
            delim = fence.group(1)
            if active_fence is None:
                if buf:
                    yield from _flush_plain("".join(buf))
                    buf = []
                active_fence = (delim[0], len(delim))
                yield True, raw_line
                continue
            if delim[0] == active_fence[0] and len(delim) >= active_fence[1]:
                active_fence = None
                yield True, raw_line
                continue
        if active_fence is not None:
            yield True, raw_line
        else:
            buf.append(raw_line)
    if buf:
        yield from _flush_plain("".join(buf))


def _find_body_draft_refs(
    body: str,
    known_files: set[str],
) -> tuple[list[str], list[str]]:
    """Find same-batch draft filenames referenced in body prose and detect escaping draft refs."""
    found: list[str] = []
    errors: list[str] = []
    sorted_files = sorted(known_files, key=len, reverse=True)
    file_pattern = (
        re.compile(
            r"(?<![A-Za-z0-9_/\\.-])("
            + "|".join(re.escape(name) for name in sorted_files)
            + r")(?!(?:[A-Za-z0-9_/\\-]|\.[A-Za-z0-9]))"
        )
        if sorted_files
        else None
    )
    escape_pattern = re.compile(r"(?:^|[\s(])((?:\.\./|\.\.\\|\.harness/issue-drafts/)[^\s),;]+?\.md)\b")

    for is_code, segment in _iter_non_code_segments(body):
        if is_code:
            continue
        for esc in escape_pattern.finditer(segment):
            errors.append(f"body contains escaping draft reference '{esc.group(1)}'")
        for leg in LEGACY_REF_PATTERN.finditer(segment):
            errors.append(f"body contains unresolved legacy reference '{leg.group(0)}'")
        if file_pattern is not None:
            for match in file_pattern.finditer(segment):
                name = match.group(1)
                if name not in found:
                    found.append(name)

    return found, errors


def _rewrite_body_refs(
    body: str,
    resolved_numbers: dict[str, str],
    target_repo: str | None,
) -> str:
    """Rewrite same-batch draft filenames (and same-repo URLs if desired) in non-code prose."""
    if not resolved_numbers:
        return body
    sorted_files = sorted(resolved_numbers.keys(), key=len, reverse=True)
    pattern = re.compile(
        r"(?<![A-Za-z0-9_/\\.-])("
        + "|".join(re.escape(name) for name in sorted_files)
        + r")(?!(?:[A-Za-z0-9_/\\-]|\.[A-Za-z0-9]))"
    )
    out: list[str] = []
    for is_code, segment in _iter_non_code_segments(body):
        if is_code:
            out.append(segment)
        else:
            out.append(pattern.sub(lambda m: f"#{resolved_numbers[m.group(1)]}", segment))
    return "".join(out)


def _parse_draft_content(
    filename: str,
    path: Path,
    raw_bytes: bytes,
    batch_files: set[str],
    published_items: dict[str, dict[str, Any]],
    target_repo: str | None,
) -> ParsedDraft:
    errors: list[str] = []
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return ParsedDraft(
            filename=filename,
            path=path,
            title=filename,
            labels=[],
            body_without_parent="",
            parent=None,
            blockers=[],
            body_draft_refs=[],
            content_sha256=_sha256_bytes(raw_bytes),
            raw_bytes=raw_bytes,
            errors=[f"file is not valid UTF-8: {exc}"],
        )

    lines = text.splitlines()
    title: str | None = None
    rest_start = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("# ") and stripped[2:].strip():
            title = stripped[2:].strip()
            rest_start = i + 1
        break

    if title is None:
        errors.append("missing '# Title' heading on first non-empty line")
        title = path.stem

    rest = "\n".join(lines[rest_start:])
    labels, body_after_labels, label_errors = parse_labels_and_body(rest)
    errors.extend(label_errors)

    parent, body_without_parent, parent_errors = _extract_parent(
        body_after_labels, batch_files, published_items
    )
    errors.extend(parent_errors)

    blockers, blocker_errors = _extract_blockers(
        body_without_parent, batch_files, published_items
    )
    errors.extend(blocker_errors)

    known_files = batch_files | set(published_items.keys())
    body_refs, body_errors = _find_body_draft_refs(body_without_parent, known_files)
    errors.extend(body_errors)

    # Reject self-references.
    if parent and parent.kind == "draft" and parent.draft_file == filename:
        errors.append(f"self-referencing parent '{filename}'")
    if any(b.kind == "draft" and b.draft_file == filename for b in blockers):
        errors.append(f"self-referencing blocker '{filename}'")
    if filename in body_refs:
        errors.append(f"self-referencing body token '{filename}'")

    return ParsedDraft(
        filename=filename,
        path=path,
        title=title,
        labels=labels,
        body_without_parent=body_without_parent,
        parent=parent,
        blockers=blockers,
        body_draft_refs=body_refs,
        content_sha256=_sha256_bytes(raw_bytes),
        raw_bytes=raw_bytes,
        errors=errors,
    )


def _topological_sort(drafts: dict[str, ParsedDraft]) -> tuple[list[str], list[str]]:
    """Compute deterministic topological order; return (order, cycle_errors)."""
    pending_names = sorted(drafts.keys())
    deps: dict[str, set[str]] = {name: set() for name in pending_names}
    dependents: dict[str, set[str]] = {name: set() for name in pending_names}

    for name, draft in drafts.items():
        targets: list[str] = []
        if draft.parent and draft.parent.kind == "draft" and draft.parent.draft_file in drafts:
            targets.append(draft.parent.draft_file)
        for blocker in draft.blockers:
            if blocker.kind == "draft" and blocker.draft_file in drafts:
                targets.append(blocker.draft_file)
        for ref_name in draft.body_draft_refs:
            if ref_name in drafts:
                targets.append(ref_name)
        for target in targets:
            if target != name:
                deps[name].add(target)
                dependents[target].add(name)

    ready = sorted(name for name in pending_names if not deps[name])
    order: list[str] = []
    remaining_deps = {name: set(targets) for name, targets in deps.items()}

    while ready:
        current = ready.pop(0)
        order.append(current)
        for child in sorted(dependents[current]):
            remaining_deps[child].discard(current)
            if not remaining_deps[child]:
                ready.append(child)
                ready.sort()

    if len(order) == len(pending_names):
        return order, []

    # Trace an explicit cycle for a clear diagnostic message.
    stuck = sorted(set(pending_names) - set(order))
    visited: dict[str, int] = {}
    stack: list[str] = []
    cycle_path: list[str] = []

    def _dfs(node: str) -> bool:
        visited[node] = 1
        stack.append(node)
        for nxt in sorted(deps[node]):
            if nxt not in stuck:
                continue
            if visited.get(nxt) == 1:
                idx = stack.index(nxt)
                cycle_path.extend(stack[idx:] + [nxt])
                return True
            if visited.get(nxt, 0) == 0 and _dfs(nxt):
                return True
        stack.pop()
        visited[node] = 2
        return False

    for node in stuck:
        if visited.get(node, 0) == 0 and _dfs(node):
            break

    if cycle_path:
        desc = " -> ".join(cycle_path)
    else:
        desc = ", ".join(stuck)
    return order, [f"dependency cycle detected: {desc}"]


# ---------------------------------------------------------------------------
# Batch resolution & full offline validation
# ---------------------------------------------------------------------------


def resolve_batch_selector(root: Path, batch_selector: str | None) -> tuple[str, Path | None, str | None]:
    """Resolve a batch selector safely without guessing between ambiguous batches.

    Returns (batch_id, batch_dir_or_none_for_legacy, legacy_session_or_none).
    """
    root = Path(root).resolve()
    drafts_root = root / DRAFTS_DIR
    available = list_batches(root)

    if batch_selector is None:
        if not available:
            raise IssueWorkflowError(
                f"No draft batches found under {DRAFTS_DIR.as_posix()}/. "
                "Start a batch with `start` before drafting or publishing."
            )
        if len(available) > 1:
            listing = "\n".join(
                f"  - {b['id']} ({b['draft_count']} draft(s), repo: {b['repository'] or 'unset'})"
                for b in available
            )
            raise IssueWorkflowError(
                "Multiple draft batches exist; refusing to guess. Pass --batch <id>:\n" + listing
            )
        only = available[0]
        if only["legacy"]:
            return only["id"], None, only["legacy_session"]
        return only["id"], drafts_root / only["id"], None

    raw = batch_selector.strip()
    if not raw:
        raise IssueWorkflowError("Invalid --batch: value cannot be empty.")

    # Reject absolute paths or traversal attempts.
    normalized = raw.replace("\\", "/").rstrip("/")
    if normalized.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", normalized):
        raise IssueWorkflowError(f"Invalid --batch '{batch_selector}': must be a batch ID inside {DRAFTS_DIR.as_posix()}/.")

    prefix = DRAFTS_DIR.as_posix() + "/"
    if normalized.startswith(prefix):
        normalized = normalized[len(prefix):]
    elif normalized.startswith("./" + prefix):
        normalized = normalized[len("./" + prefix):]

    if ".." in normalized.split("/") or "/" in normalized or not BATCH_ID_PATTERN.fullmatch(normalized):
        raise IssueWorkflowError(
            f"Invalid --batch '{batch_selector}': escaping or malformed batch path."
        )

    # Check legacy match first if it doesn't exist as a portable directory.
    candidate = drafts_root / normalized
    if candidate.is_symlink():
        raise IssueWorkflowError(f"Invalid --batch '{batch_selector}': symlinks are not allowed.")
    if candidate.exists():
        if not candidate.is_dir():
            raise IssueWorkflowError(f"Invalid --batch '{batch_selector}': target is not a batch directory.")
        resolved_root = drafts_root.resolve()
        resolved_candidate = candidate.resolve()
        if resolved_candidate.parent != resolved_root:
            raise IssueWorkflowError(f"Invalid --batch '{batch_selector}': path escapes {DRAFTS_DIR.as_posix()}/.")
        return normalized, resolved_candidate, None

    # Check legacy flat session groups.
    legacy_groups = _discover_legacy_groups(drafts_root)
    matches = [
        sid
        for sid in legacy_groups
        if sid == normalized or f"legacy-{sid[:8]}" == normalized
    ]
    if len(matches) == 1:
        return f"legacy-{matches[0][:8]}", None, matches[0]
    if len(matches) > 1:
        raise IssueWorkflowError(f"Ambiguous legacy batch selector '{batch_selector}'.")

    raise IssueWorkflowError(f"Draft batch not found: '{batch_selector}'. Run `list` to see available batches.")


def validate_batch(
    root: Path,
    batch_selector: str | None = None,
    repo_override: str | None = None,
) -> BatchPlan:
    """Validate an entire batch offline before any mutation."""
    root = Path(root).resolve()
    batch_id, batch_dir, legacy_session = resolve_batch_selector(root, batch_selector)
    local_repo = detect_local_repository(root)
    explicit_repo = validate_repo_slug(repo_override) if repo_override else None

    errors: list[str] = []
    drafts: dict[str, ParsedDraft] = {}
    already_published: dict[str, dict[str, Any]] = {}
    in_progress: dict[str, dict[str, Any]] = {}

    if legacy_session is not None:
        # Build an offline preview plan for a legacy 2.3.14 session without touching disk.
        drafts_root = root / DRAFTS_DIR
        group = _discover_legacy_groups(drafts_root)[legacy_session]
        all_entries: list[tuple[int, Path, bool]] = []
        for path in group["drafts"]:
            m = LEGACY_FILENAME_PATTERN.match(path.name)
            if m:
                all_entries.append((int(m["index"]), path, False))
        for path in group["publishing"]:
            m = LEGACY_PUBLISHING_PATTERN.match(path.name)
            if m:
                all_entries.append((int(m["index"]), path, True))
        all_entries.sort(key=lambda item: item[0])

        index_to_name: dict[str, str] = {}
        used_names: set[str] = set()
        raw_texts: dict[Path, str] = {}
        for idx, path, _ in all_entries:
            text = path.read_text(encoding="utf-8-sig")
            raw_texts[path] = text
            candidate = _legacy_target_filename(idx, _extract_raw_title(text))
            if candidate in used_names:
                candidate = f"{idx:02d}-issue-{idx}.md"
            used_names.add(candidate)
            index_to_name[str(idx)] = candidate

        repository = explicit_repo or local_repo
        if not repository:
            errors.append("target repository is unknown; configure a GitHub remote or pass --repo owner/name")

        for idx, path, was_publishing in all_entries:
            virtual_name = index_to_name[str(idx)]
            rewritten = _rewrite_legacy_labels(
                LEGACY_REF_PATTERN.sub(
                    lambda m: index_to_name[m.group(2)]
                    if m.group(1) == legacy_session and m.group(2) in index_to_name
                    else m.group(0),
                    raw_texts[path],
                )
            )
            parsed = _parse_draft_content(
                virtual_name, path, rewritten.encode("utf-8"), set(used_names), {}, repository
            )
            drafts[virtual_name] = parsed
            if was_publishing:
                in_progress[virtual_name] = {"status": "creating", "legacy_interrupted": True}
            for err in parsed.errors:
                errors.append(f"{path.name}: {err}")

        order, cycle_errors = _topological_sort(drafts)
        errors.extend(cycle_errors)
        digest_input = json.dumps(
            {
                "repo": repository,
                "files": [(name, drafts[name].content_sha256) for name in sorted(drafts)],
            },
            sort_keys=True,
        )
        return BatchPlan(
            batch_id=batch_id,
            batch_dir=None,
            is_legacy=True,
            legacy_session=legacy_session,
            repository=repository,
            batch_digest=hashlib.sha256(digest_input.encode("utf-8")).hexdigest(),
            drafts=drafts,
            order=order,
            already_published={},
            in_progress=in_progress,
            errors=errors,
            meta={"id": batch_id, "repository": repository, "items": {}},
        )

    assert batch_dir is not None
    meta = _load_batch_meta(batch_dir)
    recorded_repo = meta.get("repository")
    if recorded_repo:
        recorded_repo = validate_repo_slug(str(recorded_repo))

    # Repository mismatch protection: refuse before side effects!
    if recorded_repo and explicit_repo and recorded_repo.casefold() != explicit_repo.casefold():
        errors.append(
            f"repository mismatch: batch targets '{recorded_repo}' but --repo is '{explicit_repo}'"
        )
    if recorded_repo and local_repo and recorded_repo.casefold() != local_repo.casefold():
        errors.append(
            f"repository mismatch: batch targets '{recorded_repo}' but current checkout remote is '{local_repo}'"
        )
    if explicit_repo and local_repo and not recorded_repo and explicit_repo.casefold() != local_repo.casefold():
        # Explicit --repo on a batch without a recorded repo is allowed (e.g. overriding),
        # so we use explicit_repo.
        pass

    repository = recorded_repo or explicit_repo or local_repo
    if not repository:
        errors.append("target repository is unknown; configure a GitHub remote or pass --repo owner/name")

    # Inspect batch directory entries safely.
    batch_files: set[str] = set()
    file_paths: dict[str, Path] = {}
    resolved_batch = batch_dir.resolve()
    for entry in sorted(batch_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            errors.append(f"{entry.name}: symlinks inside a batch directory are not allowed")
            continue
        if entry.is_dir():
            errors.append(f"{entry.name}/: nested directories inside a batch are not allowed")
            continue
        if not entry.name.endswith(".md"):
            continue
        if not DRAFT_FILENAME_PATTERN.fullmatch(entry.name):
            errors.append(f"{entry.name}: invalid draft filename (use readable ASCII letters, digits, '-', '_', '.' ending in '.md')")
            continue
        if entry.resolve().parent != resolved_batch:
            errors.append(f"{entry.name}: draft file escapes batch directory")
            continue
        batch_files.add(entry.name)
        file_paths[entry.name] = entry

    items_meta = meta.get("items") or {}
    for item_name, record in items_meta.items():
        if not isinstance(record, dict):
            continue
        status = record.get("status")
        if status == "published":
            already_published[item_name] = record
        elif status in {"creating", "created"}:
            in_progress[item_name] = record

    if not batch_files and not already_published and not in_progress:
        errors.append(f"batch '{batch_id}' contains no Markdown draft files")

    for name in sorted(batch_files):
        raw_bytes = file_paths[name].read_bytes()
        parsed = _parse_draft_content(
            name, file_paths[name], raw_bytes, batch_files, already_published, repository
        )
        drafts[name] = parsed
        for err in parsed.errors:
            errors.append(f"{name}: {err}")

    order, cycle_errors = _topological_sort(drafts)
    errors.extend(cycle_errors)

    digest_input = json.dumps(
        {
            "repo": repository,
            "files": [(name, drafts[name].content_sha256) for name in sorted(drafts)],
        },
        sort_keys=True,
    )
    batch_digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()

    return BatchPlan(
        batch_id=batch_id,
        batch_dir=batch_dir,
        is_legacy=False,
        legacy_session=None,
        repository=repository,
        batch_digest=batch_digest,
        drafts=drafts,
        order=order,
        already_published=already_published,
        in_progress=in_progress,
        errors=errors,
        meta=meta,
    )


# ---------------------------------------------------------------------------
# Body-limit splitting (preserved from 2.3.14)
# ---------------------------------------------------------------------------


def _fence_at(text: str, end: int) -> tuple[str, str] | None:
    """Return (reopen line, closing delimiter) when *end* is inside a fence."""
    active: tuple[str, str] | None = None
    for line in text[:end].splitlines():
        match = FENCE_PATTERN.match(line)
        if not match:
            continue
        delimiter, info = match.groups()
        if active is None:
            active = (delimiter + info, delimiter[0] * len(delimiter))
        elif delimiter[0] == active[1][0] and len(delimiter) >= len(active[1]):
            active = None
    return active


def _split_position(text: str, limit: int) -> int:
    """Choose a Markdown-friendly boundary no later than *limit*."""
    window = text[: limit + 1]
    paragraphs = [m.end() for m in re.finditer(r"\n[ \t]*\n", window)]
    lines = [m.end() for m in re.finditer(r"\n", window)]
    wanted = set(paragraphs) | set(lines)
    outside: set[int] = set()
    active: tuple[str, str] | None = None
    offset = 0
    for raw_line in window.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        match = FENCE_PATTERN.match(line)
        if match:
            delimiter, info = match.groups()
            if active is None:
                active = (delimiter + info, delimiter[0] * len(delimiter))
            elif delimiter[0] == active[1][0] and len(delimiter) >= len(active[1]):
                active = None
        offset += len(raw_line)
        if offset in wanted and active is None:
            outside.add(offset)
    for candidates in (paragraphs, lines):
        usable = [position for position in candidates if position in outside]
        if usable:
            return usable[-1]
    for candidates in (paragraphs, lines):
        if candidates:
            return candidates[-1]
    return min(limit, len(text))


def chunk_markdown(body: str, limit: int) -> list[str]:
    """Split Markdown deterministically, repairing fences only when necessary."""
    if len(body) <= limit:
        return [body]
    chunks: list[str] = []
    remaining = body
    while len(remaining) > limit:
        original = remaining
        cut = _split_position(remaining, limit)
        fence = _fence_at(remaining, cut)
        if fence:
            reopen, close = fence
            repair_cost = len(close) + 1
            if cut + repair_cost > limit:
                cut = _split_position(remaining, limit - repair_cost)
                fence = _fence_at(remaining, cut)
            if fence:
                reopen, close = fence
                before, after = remaining[:cut], remaining[cut:]
                separator = "" if before.endswith("\n") else "\n"
                piece = before + separator + close
                remaining = reopen + "\n" + after
            else:
                piece = remaining[:cut]
                remaining = remaining[cut:]
        else:
            piece = remaining[:cut]
            remaining = remaining[cut:]
        if not piece or len(piece) > limit:
            piece, remaining = original[:limit], original[limit:]
        chunks.append(piece)
    chunks.append(remaining)
    return chunks


def render_parts(body: str) -> list[str]:
    """Render a body as one issue body plus any continuation comments."""
    if len(body) <= GITHUB_BODY_LIMIT:
        return [body]
    content_limit = CHUNK_TARGET - 512
    while True:
        chunks = chunk_markdown(body, content_limit)
        total = len(chunks)
        rendered = []
        for index, chunk in enumerate(chunks, 1):
            if index == 1:
                heading = (
                    f"> **Part 1 of {total}.** The remaining parts follow in "
                    "continuation comments."
                )
            else:
                heading = f"## Continuation - Part {index} of {total}"
            rendered.append(f"{heading}\n\n{chunk}")
        largest = max(map(len, rendered))
        if largest <= CHUNK_TARGET:
            if any(len(payload) > GITHUB_BODY_LIMIT for payload in rendered):
                raise ValueError("rendered issue part exceeds GitHub's body limit")
            return rendered
        content_limit -= largest - CHUNK_TARGET + 16
        if content_limit <= 0:
            raise ValueError("generated continuation metadata exceeds payload target")


# ---------------------------------------------------------------------------
# The `gh` boundary (REST API for native sub-issues, blockers, comments)
# ---------------------------------------------------------------------------


def run_gh(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Run `gh` with optional monotonic deadline and UTF-8 text decoding."""
    deadline = GH_DEADLINE.get()
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(args, 0)
        kwargs["timeout"] = min(30, remaining)
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    kwargs.setdefault("encoding", "utf-8")
    return subprocess.run(args, **kwargs)


def _run_with_body_file(args: list[str], body: str) -> subprocess.CompletedProcess[str]:
    """Pass Markdown body via UTF-8 LF temp file to avoid Windows cmdline limits."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".md", delete=False, encoding="utf-8", newline="\n"
    ) as tmp:
        tmp.write(body)
        tmp_path = tmp.name
    try:
        return run_gh([*args, "--body-file", tmp_path])
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def ensure_labels(repo: str, labels: list[str]) -> list[str]:
    """Create missing labels without overwriting existing label color/description."""
    warnings: list[str] = []
    seen: set[str] = set()
    for name in labels:
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        color, description = CANONICAL_LABELS.get(name, ("EDEDED", ""))
        try:
            result = run_gh([
                "gh", "label", "create", name,
                "--repo", repo,
                "--color", color,
                "--description", description,
            ])
        except (OSError, subprocess.TimeoutExpired) as exc:
            warnings.append(f"WARN could not ensure label '{name}': {exc}")
            continue
        combined = (result.stderr or result.stdout or "").strip()
        if result.returncode != 0 and "already exists" in combined.lower():
            continue
        if result.returncode != 0:
            warnings.append(f"WARN could not ensure label '{name}': {combined}")
    return warnings


def gh_create_issue(
    repo: str,
    title: str,
    body: str,
    labels: list[str],
) -> tuple[bool, str, bool]:
    """Create one issue via `gh issue create --body-file`.

    Returns (ok, url_or_error, uncertain). `uncertain` is True on timeouts or
    ambiguous transport failures where GitHub may have created the issue.
    """
    args = ["gh", "issue", "create", "--repo", repo, "--title", title]
    for label in labels:
        args += ["--label", label]
    try:
        result = _run_with_body_file(args, body)
    except subprocess.TimeoutExpired as exc:
        return False, f"timed out waiting for gh issue create ({exc})", True
    except OSError as exc:
        return False, f"failed to invoke gh: {exc}", False

    if result.returncode != 0:
        err = (result.stderr or result.stdout or "unknown gh error").strip()
        uncertain = any(
            token in err.lower()
            for token in ("timeout", "timed out", "connection reset", "eof", "502", "503", "504")
        )
        return False, err, uncertain

    stdout = (result.stdout or "").strip()
    url = stdout.splitlines()[-1].strip() if stdout else ""
    if not re.fullmatch(r"https?://[^/]+/[^/]+/[^/]+/issues/\d+", url):
        return False, f"gh returned no valid issue URL (got: {url!r})", True
    return True, url, False


def gh_get_issue(repo: str, number: int) -> tuple[bool, dict[str, Any] | str]:
    try:
        result = run_gh(["gh", "api", f"repos/{repo}/issues/{number}"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown gh api error").strip()
    try:
        data = json.loads(result.stdout or "{}")
    except ValueError:
        return False, "gh api returned malformed JSON"
    if not isinstance(data, dict) or not isinstance(data.get("id"), int):
        return False, "gh api issue response missing integer 'id'"
    return True, data


def gh_list_issues_by_title(repo: str, title: str) -> tuple[bool, list[dict[str, Any]] | str]:
    try:
        result = run_gh([
            "gh", "issue", "list",
            "--repo", repo,
            "--search", f"{title} in:title",
            "--state", "all",
            "--limit", "50",
            "--json", "number,title,url,body,labels,createdAt",
        ])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown gh error").strip()
    try:
        data = json.loads(result.stdout or "[]")
    except ValueError:
        return False, "gh returned malformed JSON"
    if not isinstance(data, list):
        return False, "gh returned an unexpected JSON shape"
    return True, [
        issue for issue in data if isinstance(issue, dict) and issue.get("title") == title
    ]


def gh_list_comments(repo: str, number: int) -> tuple[bool, list[dict[str, Any]] | str]:
    try:
        result = run_gh(["gh", "api", f"repos/{repo}/issues/{number}/comments?per_page=100"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown gh error").strip()
    try:
        data = json.loads(result.stdout or "[]")
    except ValueError:
        return False, "gh api returned malformed JSON for comments"
    if not isinstance(data, list):
        return False, "gh api returned unexpected comments shape"
    return True, [c for c in data if isinstance(c, dict)]


def gh_comment_issue(repo: str, number: int, body: str) -> tuple[bool, str]:
    try:
        result = _run_with_body_file(["gh", "issue", "comment", str(number), "--repo", repo], body)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown gh error").strip()
    return True, (result.stdout or "").strip()


def gh_get_parent(repo: str, child_number: int) -> tuple[bool, dict[str, Any] | None | str]:
    try:
        result = run_gh(["gh", "api", f"repos/{repo}/issues/{child_number}/parent"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip()
        if "404" in err or "not found" in err.lower():
            return True, None
        return False, err or "unknown gh api error"
    raw = (result.stdout or "").strip()
    if not raw or raw == "null":
        return True, None
    try:
        data = json.loads(raw)
    except ValueError:
        return False, "gh api returned malformed JSON for parent"
    if data is None:
        return True, None
    if not isinstance(data, dict):
        return False, "gh api returned unexpected parent shape"
    return True, data


def gh_add_sub_issue(parent_repo: str, parent_number: int, child_database_id: int) -> tuple[bool, str]:
    try:
        result = run_gh([
            "gh", "api", "--method", "POST",
            f"repos/{parent_repo}/issues/{parent_number}/sub_issues",
            "-F", f"sub_issue_id={child_database_id}",
        ])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "unknown gh api error").strip()
        if "already" in err.lower() and "sub" in err.lower():
            return True, ""
        return False, err
    return True, ""


def gh_list_blocked_by(repo: str, issue_number: int) -> tuple[bool, list[dict[str, Any]] | str]:
    try:
        result = run_gh(["gh", "api", f"repos/{repo}/issues/{issue_number}/dependencies/blocked_by"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr or result.stdout or "unknown gh api error").strip()
    try:
        data = json.loads(result.stdout or "[]")
    except ValueError:
        return False, "gh api returned malformed JSON for blocked_by"
    if not isinstance(data, list):
        return False, "gh api returned unexpected blocked_by shape"
    return True, [item for item in data if isinstance(item, dict)]


def gh_add_blocked_by(repo: str, issue_number: int, blocker_database_id: int) -> tuple[bool, str]:
    try:
        result = run_gh([
            "gh", "api", "--method", "POST",
            f"repos/{repo}/issues/{issue_number}/dependencies/blocked_by",
            "-F", f"issue_id={blocker_database_id}",
        ])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "unknown gh api error").strip()
        if "already" in err.lower() and ("block" in err.lower() or "depend" in err.lower()):
            return True, ""
        return False, err
    return True, ""


# ---------------------------------------------------------------------------
# Reconciliation, dry run, and resumable publication
# ---------------------------------------------------------------------------


def _issue_label_names(issue: dict[str, Any]) -> list[str]:
    raw = issue.get("labels") or []
    names: list[str] = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
    return sorted(names, key=str.casefold)


def _reconcile_creating_item(
    repo: str,
    filename: str,
    record: dict[str, Any],
) -> tuple[str, dict[str, Any] | str]:
    """Reconcile an interrupted `creating` item without ever guessing from title alone.

    Returns:
      ("found", issue_dict)   - verified exact match on title + body SHA-256 + labels
      ("missing", "")         - confirmed no matching/conflicting issue exists; safe to create
      ("uncertain", message)  - title-only collision, multiple matches, or query error
    """
    title = str(record.get("title") or "")
    expected_body_sha = str(record.get("body_sha256") or "")
    expected_labels = sorted((record.get("expected_labels") or []), key=str.casefold)

    ok, found = gh_list_issues_by_title(repo, title)
    if not ok or isinstance(found, str):
        return "uncertain", (
            f"{filename} was interrupted during creation and GitHub could not be queried: {found}. "
            "Check GitHub manually, then rerun `publish`."
        )

    if not found:
        return "missing", ""

    exact_matches: list[dict[str, Any]] = []
    title_only_collisions: list[dict[str, Any]] = []
    for candidate in found:
        body_sha = _sha256_text(str(candidate.get("body") or ""))
        cand_labels = _issue_label_names(candidate)
        if expected_body_sha and body_sha == expected_body_sha and cand_labels == expected_labels:
            exact_matches.append(candidate)
        else:
            title_only_collisions.append(candidate)

    if len(exact_matches) == 1:
        return "found", exact_matches[0]

    if len(exact_matches) > 1:
        urls = ", ".join(str(item.get("url") or f"#{item.get('number')}") for item in exact_matches)
        return "uncertain", (
            f"{filename} matched multiple GitHub issues with identical title and body ({urls}). "
            "Reconcile duplicates on GitHub before rerunning."
        )

    # Zero exact matches, but at least one issue shares the same title with a different body/labels.
    # NEVER guess from title alone!
    urls = ", ".join(str(item.get("url") or f"#{item.get('number')}") for item in title_only_collisions)
    return "uncertain", (
        f"{filename} was interrupted during creation; found existing issue(s) sharing title "
        f"\"{title}\" ({urls}) whose body or labels do not match this draft. "
        "Refusing to guess from title alone. Inspect GitHub to confirm whether your draft was "
        "created, then either remove the draft or rename/reconcile before rerunning."
    )


def _format_dry_run(plan: BatchPlan) -> dict[str, Any]:
    resolved_preview: dict[str, str] = {}
    for name, rec in plan.already_published.items():
        if rec.get("issue_number") is not None:
            resolved_preview[name] = str(rec["issue_number"])

    entries: list[dict[str, Any]] = []
    lines: list[str] = [
        "Dry run -- offline preview (no GitHub calls, no files modified)",
        f"Batch: {plan.batch_id}",
        f"Repository: {plan.repository or '(unknown)'}",
        f"Batch digest: {plan.batch_digest}",
    ]
    if plan.is_legacy:
        lines.append("Note: Legacy 2.3.14 flat drafts detected; live `publish` will migrate them into a portable batch first.")
    lines.append("")

    if plan.already_published:
        lines.append(f"Already published ({len(plan.already_published)}):")
        for name in sorted(plan.already_published):
            rec = plan.already_published[name]
            lines.append(f"  - {name} -> #{rec.get('issue_number')} ({rec.get('issue_url') or ''})")
        lines.append("")

    if plan.errors:
        lines.append(f"Validation errors ({len(plan.errors)}):")
        for err in plan.errors:
            lines.append(f"  ERROR  {err}")
        lines.append("")

    if plan.order:
        lines.append(f"Publication order ({len(plan.order)} draft(s)):")
        for idx, name in enumerate(plan.order, 1):
            draft = plan.drafts[name]
            resolved_preview[name] = f"NEW-{idx}"
            parent_disp = draft.parent.display(plan.repository) if draft.parent else "none"
            blockers_disp = [b.display(plan.repository) for b in draft.blockers]
            rewritten = _rewrite_body_refs(draft.body_without_parent, resolved_preview, plan.repository)
            parts = render_parts(rewritten)
            status_note = ""
            if name in plan.in_progress:
                status_note = f" [resuming: {plan.in_progress[name].get('status')}]"
            lines.append(f"{idx}. {draft.title}{status_note}")
            lines.append(f"   File: {name}")
            lines.append(f"   Labels: {', '.join(draft.labels) if draft.labels else '(none)'}")
            lines.append(f"   Parent: {parent_disp}")
            lines.append(f"   Blocked by: {', '.join(blockers_disp) if blockers_disp else 'none'}")
            if len(parts) > 1:
                lines.append(f"   Body: {len(parts)} parts ({len(parts) - 1} continuation comment(s))")
            lines.append("")
            entries.append({
                "order": idx,
                "file": name,
                "title": draft.title,
                "labels": draft.labels,
                "parent": parent_disp if draft.parent else None,
                "blocked_by": blockers_disp,
                "parts": len(parts),
                "resuming": plan.in_progress.get(name, {}).get("status"),
            })

    ok = len(plan.errors) == 0
    if ok:
        lines.append(f"Dry run valid: {len(plan.order)} draft(s) ready to publish to {plan.repository}.")
        lines.append("Nothing published. This offline preview does not verify GitHub permissions.")
    else:
        lines.append(f"Dry run failed with {len(plan.errors)} error(s). Fix errors before publishing.")

    return {
        "ok": ok,
        "dry": True,
        "batch_id": plan.batch_id,
        "repository": plan.repository,
        "batch_digest": plan.batch_digest,
        "is_legacy": plan.is_legacy,
        "already_published": plan.already_published,
        "entries": entries,
        "errors": plan.errors,
        "report": "\n".join(lines),
    }


def _resolve_ref_target(
    ref: IssueRef,
    target_repo: str,
    resolved_items: dict[str, dict[str, Any]],
) -> tuple[str, int, int | None]:
    """Return (repo, number, optional_database_id) for a resolved Parent or Blocked by ref."""
    if ref.kind == "draft":
        assert ref.draft_file is not None
        rec = resolved_items.get(ref.draft_file)
        if not rec or rec.get("issue_number") is None:
            raise IssueWorkflowError(f"referenced draft '{ref.draft_file}' has not been published yet")
        return target_repo, int(rec["issue_number"]), rec.get("issue_id")
    assert ref.number is not None
    return ref.repo or target_repo, int(ref.number), None


def _ensure_issue_database_id(
    repo: str,
    number: int,
    cached_id: int | None,
    id_cache: dict[tuple[str, int], int],
) -> tuple[bool, int | str]:
    if isinstance(cached_id, int):
        id_cache[(repo.casefold(), number)] = cached_id
        return True, cached_id
    key = (repo.casefold(), number)
    if key in id_cache:
        return True, id_cache[key]
    ok, data = gh_get_issue(repo, number)
    if not ok or isinstance(data, str):
        return False, str(data)
    db_id = int(data["id"])
    id_cache[key] = db_id
    return True, db_id


def publish_batch(
    root: Path,
    *,
    batch_selector: str | None = None,
    dry: bool = False,
    repo_override: str | None = None,
    expected_digest: str | None = None,
) -> dict[str, Any]:
    """Validate and preview (`dry=True`) or publish (`dry=False`) a draft batch."""
    root = Path(root).resolve()

    if dry:
        plan = validate_batch(root, batch_selector=batch_selector, repo_override=repo_override)
        return _format_dry_run(plan)

    # First resolve selector to know lock key and whether legacy migration is needed.
    batch_id, batch_dir, legacy_session = resolve_batch_selector(root, batch_selector)
    lock_key = f"legacy-{legacy_session}" if legacy_session else batch_id

    with file_lock(batch_lock_path(root, lock_key)) as acquired:
        if not acquired:
            raise IssueWorkflowError(
                f"Another publish is already running for batch '{batch_id}'. "
                "Wait for it to finish, then retry."
            )

        # Validate BEFORE migrating or mutating anything!
        pre_plan = validate_batch(root, batch_selector=batch_selector, repo_override=repo_override)
        if expected_digest and pre_plan.batch_digest != expected_digest:
            raise IssueWorkflowError(
                f"Batch '{pre_plan.batch_id}' changed since preview "
                f"(expected digest {expected_digest}, found {pre_plan.batch_digest}). "
                "Re-run `publish --dry` to review the updated drafts before publishing."
            )
        if pre_plan.errors:
            result = _format_dry_run(pre_plan)
            result["dry"] = False
            result["report"] = (
                f"Validation failed for batch '{pre_plan.batch_id}'; nothing was published.\n\n"
                + "\n".join(f"  ERROR  {err}" for err in pre_plan.errors)
            )
            return result

        # Migrate legacy flat session into a portable batch now that validation passed.
        if legacy_session is not None:
            migrated = migrate_legacy_session(root, session_id=legacy_session, repo=repo_override)
            batch_id = migrated[0]["id"]
            batch_dir = (root / DRAFTS_DIR / batch_id).resolve()
            plan = validate_batch(root, batch_selector=batch_id, repo_override=repo_override)
            if plan.errors:
                return {
                    "ok": False,
                    "dry": False,
                    "batch_id": batch_id,
                    "repository": plan.repository,
                    "errors": plan.errors,
                    "published": [],
                    "report": "Validation failed after migration:\n" + "\n".join(plan.errors),
                }
        else:
            plan = pre_plan

        assert plan.batch_dir is not None
        assert plan.repository is not None
        batch_dir = plan.batch_dir
        repo = plan.repository
        meta = plan.meta
        if not meta.get("repository"):
            meta["repository"] = repo
            _save_batch_meta(batch_dir, meta)

        items_meta: dict[str, dict[str, Any]] = meta.setdefault("items", {})
        report: list[str] = [
            f"Publishing batch: {plan.batch_id}",
            f"Repository: {repo}",
            "",
        ]
        warnings: list[str] = []
        failures: list[str] = []
        published_records: list[dict[str, Any]] = []
        id_cache: dict[tuple[str, int], int] = {}

        # Pre-seed resolved items from previously published entries in `.batch.json`.
        resolved_items: dict[str, dict[str, Any]] = {}
        resolved_numbers: dict[str, str] = {}
        for name, rec in items_meta.items():
            if isinstance(rec, dict) and rec.get("issue_number") is not None:
                resolved_items[name] = rec
                resolved_numbers[name] = str(rec["issue_number"])
                if isinstance(rec.get("issue_id"), int):
                    id_cache[(repo.casefold(), int(rec["issue_number"]))] = int(rec["issue_id"])

        # Ensure all labels needed by drafts in this batch exist (create missing only).
        needed_labels: list[str] = []
        for name in plan.order:
            needed_labels.extend(plan.drafts[name].labels)
        if needed_labels:
            label_warnings = ensure_labels(repo, needed_labels)
            warnings.extend(label_warnings)
            for w in label_warnings:
                report.append(f"  {w}")

        # Snapshot original draft hashes so concurrent edits mid-publish are detected safely.
        snapshot_hashes = {name: draft.content_sha256 for name, draft in plan.drafts.items()}

        for name in plan.order:
            draft = plan.drafts[name]

            # Concurrent-modification protection before mutating this item.
            if not draft.path.is_file():
                msg = f"{name}: draft file disappeared concurrently during publish; aborting."
                failures.append(msg)
                report.append(f"  FAIL  {msg}")
                break
            current_sha = _sha256_bytes(draft.path.read_bytes())
            if current_sha != snapshot_hashes[name]:
                msg = (
                    f"{name}: draft file was modified concurrently during publish; "
                    "stopping before mutating to preserve your edits. Re-run `publish` after reviewing."
                )
                failures.append(msg)
                report.append(f"  FAIL  {msg}")
                break

            # Verify all same-batch dependencies have been published.
            missing_deps: list[str] = []
            if draft.parent and draft.parent.kind == "draft":
                if draft.parent.draft_file not in resolved_numbers:
                    missing_deps.append(f"parent {draft.parent.draft_file}")
            for blocker in draft.blockers:
                if blocker.kind == "draft" and blocker.draft_file not in resolved_numbers:
                    missing_deps.append(f"blocker {blocker.draft_file}")
            for body_ref in draft.body_draft_refs:
                if body_ref not in resolved_numbers:
                    missing_deps.append(f"reference {body_ref}")
            if missing_deps:
                msg = f"{name}: skipped because prerequisite failed ({', '.join(missing_deps)})."
                failures.append(msg)
                report.append(f"  SKIP  {msg}")
                continue

            resolved_body = _rewrite_body_refs(draft.body_without_parent, resolved_numbers, repo)
            parts = render_parts(resolved_body)

            item_rec = items_meta.get(name)
            if not isinstance(item_rec, dict):
                item_rec = {}
                items_meta[name] = item_rec

            status = item_rec.get("status", "pending")

            # Phase 1: Reconcile interrupted `creating` state if needed.
            if status == "creating":
                outcome, detail = _reconcile_creating_item(repo, name, item_rec)
                if outcome == "uncertain":
                    failures.append(str(detail))
                    report.append(f"  FAIL  {detail}")
                    continue
                if outcome == "found" and isinstance(detail, dict):
                    num = int(detail["number"])
                    url = str(detail.get("url") or f"https://github.com/{repo}/issues/{num}")
                    item_rec["issue_number"] = num
                    item_rec["issue_url"] = url
                    item_rec["status"] = "created"
                    item_rec["parts_total"] = len(parts)
                    item_rec.setdefault("comments_posted", 0)
                    item_rec.setdefault("parent_linked", False)
                    item_rec.setdefault("blockers_linked", [])
                    _save_batch_meta(batch_dir, meta)
                    report.append(f"  Recovered: {name} -> #{num} ({url})")
                    status = "created"
                else:
                    # Confirmed missing on GitHub; safe to create.
                    status = "pending"

            # Phase 2: Create issue if still pending.
            if status == "pending":
                item_rec.update({
                    "status": "creating",
                    "title": draft.title,
                    "body_sha256": _sha256_text(parts[0]),
                    "expected_labels": sorted(draft.labels, key=str.casefold),
                    "parts_total": len(parts),
                    "comments_posted": 0,
                    "parent_linked": False,
                    "blockers_linked": [],
                    "create_started_at": _now_iso(),
                })
                _save_batch_meta(batch_dir, meta)

                created_ok, url_or_err, uncertain = gh_create_issue(
                    repo, draft.title, parts[0], draft.labels
                )
                if not created_ok:
                    if not uncertain:
                        item_rec["status"] = "pending"
                        _save_batch_meta(batch_dir, meta)
                    msg = (
                        f"{name}: issue creation failed: {url_or_err}. "
                        + (
                            "Outcome is uncertain (remote creation may have succeeded); "
                            "rerun `publish` on this batch to reconcile safely without duplicates."
                            if uncertain
                            else "Fix the error and rerun `publish` on this batch."
                        )
                    )
                    failures.append(msg)
                    report.append(f"  FAIL  {msg}")
                    continue

                num_match = re.search(r"/issues/(\d+)$", url_or_err)
                if not num_match:
                    msg = f"{name}: unexpected issue URL '{url_or_err}'; rerun `publish` to reconcile."
                    failures.append(msg)
                    report.append(f"  FAIL  {msg}")
                    continue

                issue_number = int(num_match.group(1))
                item_rec["issue_number"] = issue_number
                item_rec["issue_url"] = url_or_err
                item_rec["status"] = "created"
                _save_batch_meta(batch_dir, meta)
                status = "created"

            # At this point the issue exists on GitHub (`status == "created"`).
            issue_number = int(item_rec["issue_number"])
            issue_url = str(item_rec["issue_url"])
            resolved_items[name] = item_rec
            resolved_numbers[name] = str(issue_number)

            # Ensure we know this issue's database integer ID for native sub-issue/blocker links.
            if not isinstance(item_rec.get("issue_id"), int):
                id_ok, db_id_or_err = _ensure_issue_database_id(repo, issue_number, None, id_cache)
                if id_ok and isinstance(db_id_or_err, int):
                    item_rec["issue_id"] = db_id_or_err
                    _save_batch_meta(batch_dir, meta)
                elif draft.parent is not None or any(
                    b.kind == "draft" and b.draft_file == name
                    for other in plan.drafts.values()
                    for b in other.blockers
                ):
                    msg = (
                        f"{name} (#{issue_number}): could not read issue database ID for native links: "
                        f"{db_id_or_err}. Rerun `publish` on this batch to resume linking."
                    )
                    failures.append(msg)
                    report.append(f"  FAIL  {msg}")
                    continue

            # Phase 3: Continuation comments (idempotent on recovery!).
            comments_ok = True
            if len(parts) > 1 and int(item_rec.get("comments_posted", 0)) < len(parts) - 1:
                existing_bodies: set[str] = set()
                list_ok, existing_comments = gh_list_comments(repo, issue_number)
                if list_ok and isinstance(existing_comments, list):
                    existing_bodies = {
                        _sha256_text(str(c.get("body") or "")) for c in existing_comments
                    }
                elif not list_ok:
                    msg = (
                        f"{name} (#{issue_number}): could not inspect existing comments before posting "
                        f"continuations: {existing_comments}. Rerun `publish` on this batch."
                    )
                    failures.append(msg)
                    report.append(f"  FAIL  {msg}")
                    comments_ok = False

                if comments_ok:
                    posted_count = 0
                    for part_idx, payload in enumerate(parts[1:], 2):
                        payload_sha = _sha256_text(payload)
                        if payload_sha in existing_bodies:
                            posted_count += 1
                            item_rec["comments_posted"] = posted_count
                            _save_batch_meta(batch_dir, meta)
                            continue
                        ok_c, err_c = gh_comment_issue(repo, issue_number, payload)
                        if not ok_c:
                            msg = (
                                f"{name} ({issue_url}): continuation part {part_idx} of {len(parts)} "
                                f"failed: {err_c}. Rerun `publish` on this batch to post remaining parts "
                                "without duplicating the issue."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            comments_ok = False
                            break
                        posted_count += 1
                        item_rec["comments_posted"] = posted_count
                        _save_batch_meta(batch_dir, meta)
            if not comments_ok:
                continue

            # Phase 4: Native GitHub sub-issue (parent) link + API read verification.
            parent_verified_ref: str | None = None
            if draft.parent is not None:
                p_repo, p_num, _ = _resolve_ref_target(draft.parent, repo, resolved_items)
                parent_verified_ref = (
                    f"{p_repo}#{p_num}" if p_repo.casefold() != repo.casefold() else f"#{p_num}"
                )
                if not item_rec.get("parent_linked"):
                    # Check if already linked (handles timeout-after-link recovery!).
                    gp_ok, current_parent = gh_get_parent(repo, issue_number)
                    if not gp_ok:
                        msg = (
                            f"{name} ({issue_url}): could not inspect native parent link: {current_parent}. "
                            "Rerun `publish` on this batch to resume linking."
                        )
                        failures.append(msg)
                        report.append(f"  FAIL  {msg}")
                        continue
                    already_linked = (
                        isinstance(current_parent, dict)
                        and int(current_parent.get("number") or -1) == p_num
                    )
                    if not already_linked:
                        child_db_id = item_rec.get("issue_id")
                        if not isinstance(child_db_id, int):
                            id_ok, db_id_or_err = _ensure_issue_database_id(repo, issue_number, None, id_cache)
                            if not id_ok or not isinstance(db_id_or_err, int):
                                msg = (
                                    f"{name} ({issue_url}): could not fetch child database ID for parent link: "
                                    f"{db_id_or_err}. Rerun `publish` on this batch."
                                )
                                failures.append(msg)
                                report.append(f"  FAIL  {msg}")
                                continue
                            child_db_id = db_id_or_err
                            item_rec["issue_id"] = child_db_id
                            _save_batch_meta(batch_dir, meta)

                        add_ok, add_err = gh_add_sub_issue(p_repo, p_num, child_db_id)
                        if not add_ok:
                            msg = (
                                f"{name} ({issue_url}): linking as native sub-issue of {parent_verified_ref} "
                                f"failed: {add_err}. Rerun `publish` on this batch to retry without duplicating the issue."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            continue

                        # Verify native parent link via API read!
                        ver_ok, verified_parent = gh_get_parent(repo, issue_number)
                        if (
                            not ver_ok
                            or not isinstance(verified_parent, dict)
                            or int(verified_parent.get("number") or -1) != p_num
                        ):
                            msg = (
                                f"{name} ({issue_url}): native sub-issue link verification failed for parent "
                                f"{parent_verified_ref} (read back: {verified_parent!r}). "
                                "Rerun `publish` on this batch to retry."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            continue

                    item_rec["parent_linked"] = True
                    item_rec["parent_target"] = parent_verified_ref
                    _save_batch_meta(batch_dir, meta)

            # Phase 5: Native GitHub blocking dependencies (`blocked_by`) + API read verification.
            blockers_ok = True
            verified_blockers: list[str] = []
            if draft.blockers:
                already_done = set(item_rec.get("blockers_linked") or [])
                list_b_ok, remote_blockers = gh_list_blocked_by(repo, issue_number)
                if not list_b_ok or isinstance(remote_blockers, str):
                    msg = (
                        f"{name} ({issue_url}): could not read native blocked_by dependencies: "
                        f"{remote_blockers}. Rerun `publish` on this batch to resume linking."
                    )
                    failures.append(msg)
                    report.append(f"  FAIL  {msg}")
                    blockers_ok = False
                else:
                    remote_numbers = {
                        int(item["number"])
                        for item in remote_blockers
                        if isinstance(item.get("number"), int)
                    }
                    for blocker in draft.blockers:
                        b_repo, b_num, b_cached_id = _resolve_ref_target(blocker, repo, resolved_items)
                        b_key = f"{b_repo}#{b_num}"
                        b_disp = f"{b_repo}#{b_num}" if b_repo.casefold() != repo.casefold() else f"#{b_num}"
                        if b_key in already_done or b_num in remote_numbers:
                            if b_key not in already_done:
                                already_done.add(b_key)
                                item_rec["blockers_linked"] = sorted(already_done)
                                _save_batch_meta(batch_dir, meta)
                            verified_blockers.append(b_disp)
                            continue

                        id_ok, b_db_id = _ensure_issue_database_id(b_repo, b_num, b_cached_id, id_cache)
                        if not id_ok or not isinstance(b_db_id, int):
                            msg = (
                                f"{name} ({issue_url}): could not resolve database ID for blocker {b_disp}: "
                                f"{b_db_id}. Rerun `publish` on this batch."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            blockers_ok = False
                            break

                        add_ok, add_err = gh_add_blocked_by(repo, issue_number, b_db_id)
                        if not add_ok:
                            msg = (
                                f"{name} ({issue_url}): adding native blocked_by {b_disp} failed: {add_err}. "
                                "Rerun `publish` on this batch to retry without duplicating the issue."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            blockers_ok = False
                            break

                        # Verify native blocking link via API read!
                        ver_ok, ver_blockers = gh_list_blocked_by(repo, issue_number)
                        ver_numbers = (
                            {
                                int(item["number"])
                                for item in ver_blockers
                                if isinstance(item.get("number"), int)
                            }
                            if ver_ok and isinstance(ver_blockers, list)
                            else set()
                        )
                        if not ver_ok or b_num not in ver_numbers:
                            msg = (
                                f"{name} ({issue_url}): native blocked_by verification failed for {b_disp}. "
                                "Rerun `publish` on this batch to retry."
                            )
                            failures.append(msg)
                            report.append(f"  FAIL  {msg}")
                            blockers_ok = False
                            break

                        remote_numbers.add(b_num)
                        already_done.add(b_key)
                        item_rec["blockers_linked"] = sorted(already_done)
                        _save_batch_meta(batch_dir, meta)
                        verified_blockers.append(b_disp)

            if not blockers_ok:
                continue

            # Phase 6: All remote operations verified -> mark published & remove draft file.
            item_rec["status"] = "published"
            item_rec["published_at"] = _now_iso()
            _save_batch_meta(batch_dir, meta)
            with contextlib.suppress(OSError):
                draft.path.unlink()

            pub_summary = {
                "file": name,
                "number": issue_number,
                "id": item_rec.get("issue_id"),
                "url": issue_url,
                "title": draft.title,
                "labels": draft.labels,
                "parts": len(parts),
                "parent": parent_verified_ref,
                "blocked_by": verified_blockers,
            }
            published_records.append(pub_summary)

            suffix = f" ({len(parts)} parts)" if len(parts) > 1 else ""
            report.append(f"  Published: {name} -> #{issue_number} \"{draft.title}\" — {issue_url}{suffix}")
            if parent_verified_ref:
                report.append(f"             sub-issue of {parent_verified_ref} (verified)")
            if verified_blockers:
                report.append(f"             blocked by {', '.join(verified_blockers)} (verified)")

        # Cleanup completed batch directory only when zero failures and zero remaining `.md` drafts.
        remaining_drafts = sorted(
            p.name for p in batch_dir.iterdir()
            if p.is_file() and p.name.endswith(".md") and not p.name.startswith(".")
        )
        batch_cleaned = False
        if not failures and not remaining_drafts:
            with contextlib.suppress(OSError):
                (batch_dir / BATCH_META_FILE).unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                batch_dir.rmdir()
            batch_cleaned = not batch_dir.exists()

        report.append("")
        if failures:
            report.append(
                f"Published {len(published_records)} issue(s); {len(failures)} failed or skipped."
            )
            report.append(
                f"Remaining drafts and recovery state are preserved in {(DRAFTS_DIR / plan.batch_id).as_posix()}/. "
                f"Fix any reported errors and rerun `publish --batch {plan.batch_id}`."
            )
        else:
            report.append(f"Published {len(published_records)} issue(s) successfully.")

        return {
            "ok": len(failures) == 0,
            "dry": False,
            "batch_id": plan.batch_id,
            "repository": repo,
            "published": published_records,
            "warnings": warnings,
            "errors": failures,
            "remaining_drafts": remaining_drafts,
            "batch_cleaned": batch_cleaned,
            "report": "\n".join(report),
        }


# ---------------------------------------------------------------------------
# CLI entry point (`start`, `list`, `migrate`, `publish [--dry]`)
# ---------------------------------------------------------------------------


def _format_list(batches: list[dict[str, Any]]) -> str:
    if not batches:
        return f"No issue draft batches found under {DRAFTS_DIR.as_posix()}/."
    lines = [f"Issue draft batches ({len(batches)}):", ""]
    for b in batches:
        tag = " [legacy]" if b.get("legacy") else ""
        lines.append(f"- {b['id']}{tag}")
        lines.append(f"  Path: {b['path']}")
        lines.append(f"  Repository: {b['repository'] or '(unset)'}")
        lines.append(
            f"  Drafts: {b['draft_count']} remaining, "
            f"{b['published_count']} published, {b['in_progress_count']} in progress"
        )
        if b["draft_files"]:
            lines.append(f"  Files: {', '.join(b['draft_files'])}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="issue_drafts.py",
        description="Manage portable Markdown issue draft batches and publish them to GitHub.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Create a new Git-ignored issue draft batch directory.")
    p_start.add_argument("--name", help="Readable short name for the batch directory.")
    p_start.add_argument("--repo", help="Target GitHub repository in owner/name format.")
    p_start.add_argument("--root", default=".", help="Target repository root directory.")
    p_start.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    p_list = sub.add_parser("list", help="List active portable draft batches and any legacy flat drafts.")
    p_list.add_argument("--root", default=".", help="Target repository root directory.")
    p_list.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    p_migrate = sub.add_parser("migrate", help="Migrate legacy 2.3.14 flat drafts into portable batch directories.")
    p_migrate.add_argument("--batch", help="Optional legacy batch ID or session UUID to migrate.")
    p_migrate.add_argument("--repo", help="Target GitHub repository in owner/name format.")
    p_migrate.add_argument("--root", default=".", help="Target repository root directory.")
    p_migrate.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    p_pub = sub.add_parser("publish", help="Validate, preview (--dry), or publish a draft batch to GitHub.")
    p_pub.add_argument("--batch", help="Batch ID or relative path under .harness/issue-drafts/.")
    p_pub.add_argument("--dry", action="store_true", help="Offline validation and preview with zero GitHub calls.")
    p_pub.add_argument("--repo", help="Target GitHub repository in owner/name format.")
    p_pub.add_argument("--digest", help="Expected batch SHA-256 digest from a prior --dry preview.")
    p_pub.add_argument("--root", default=".", help="Target repository root directory.")
    p_pub.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")

    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    try:
        if args.command == "start":
            result = start_batch(root, name=args.name, repo=args.repo)
            if args.as_json:
                print(json.dumps({"ok": True, **result}, indent=2))
            else:
                print(f"Created draft batch: {result['id']}")
                print(f"Path: {result['path']}")
                print(f"Repository: {result['repository'] or '(unset)'}")
                if result["git_excluded"]:
                    print("Git ignore: .harness/issue-drafts/ ensured in .git/info/exclude")
            return 0

        if args.command == "list":
            batches = list_batches(root)
            if args.as_json:
                print(json.dumps({"ok": True, "batches": batches}, indent=2))
            else:
                print(_format_list(batches))
            return 0

        if args.command == "migrate":
            migrated = migrate_legacy_session(root, session_id=args.batch, repo=args.repo)
            if args.as_json:
                print(json.dumps({"ok": True, "migrated": migrated}, indent=2))
            else:
                if not migrated:
                    print("No legacy flat drafts found to migrate.")
                else:
                    for item in migrated:
                        print(f"Migrated legacy session {item['migrated_from_session']} -> {item['path']} ({len(item['files'])} file(s))")
            return 0

        if args.command == "publish":
            result = publish_batch(
                root,
                batch_selector=args.batch,
                dry=args.dry,
                repo_override=args.repo,
                expected_digest=args.digest,
            )
            if args.as_json:
                print(json.dumps(result, indent=2))
            else:
                print(result["report"])
            return 0 if result["ok"] else (2 if args.dry else 1)

        parser.error(f"Unknown command: {args.command}")
        return 2
    except IssueWorkflowError as exc:
        if getattr(args, "as_json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
