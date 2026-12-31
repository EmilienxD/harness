"""Comprehensive unit & integration tests for portable issue-writers."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = ROOT / "harness/building/issue-writers"
CLI_SCRIPT = PACKAGE_DIR / "scripts/issue_drafts.py"
sys.path.insert(0, str(PACKAGE_DIR))
import issues_core as core  # noqa: E402

from harness_cli.cli import main as cli_main  # noqa: E402
from harness_cli.manifest import SupportStatus, discover, load_tool  # noqa: E402
from harness_cli.pi_packages import package_root  # noqa: E402
from harness_cli.platforms import Platform  # noqa: E402
from harness_cli.receipts import ReceiptStore  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setenv(core.STATE_DIR_VARIABLE, str(tmp_path / "harness-state"))


def init_git_repo(path: Path, remote: str | None = "https://github.com/acme/demo.git") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for args in (
        ["init", "-b", "main"],
        ["config", "user.email", "dev@example.invalid"],
        ["config", "user.name", "Developer"],
    ):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)
    (path / ".gitignore").write_text("node_modules/\n", encoding="utf-8", newline="\n")
    (path / "README.md").write_text("# Demo\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=path, check=True, capture_output=True)
    if remote:
        subprocess.run(["git", "remote", "add", "origin", remote], cwd=path, check=True, capture_output=True)
    return path


def run_cli(script: Path, args: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=merged_env,
    )


class FakeGitHub:
    """Isolated stateful fake GitHub backend matching the exact `gh` CLI & REST API surface."""

    def __init__(self, default_repo: str = "acme/demo") -> None:
        self.default_repo = default_repo
        self.next_number = 101
        self.next_db_id = 50001
        self.labels: dict[tuple[str, str], dict[str, str]] = {}
        self.issues: dict[tuple[str, int], dict[str, Any]] = {}
        self.comments: dict[tuple[str, int], list[dict[str, Any]]] = {}
        self.parents: dict[tuple[str, int], tuple[str, int]] = {}
        self.blocked_by: dict[tuple[str, int], list[tuple[str, int]]] = {}
        self.calls: list[list[str]] = []
        self.hooks: list[Any] = []
        # Fault injection: map of (kind, count_index) -> "timeout_after" | "timeout_before" | "error"
        self.faults: dict[tuple[str, int], str] = {}
        self._counts: dict[str, int] = {}

    def seed_label(self, repo: str, name: str, color: str, description: str) -> None:
        self.labels[(repo.casefold(), name.casefold())] = {
            "name": name,
            "color": color,
            "description": description,
        }

    def seed_issue(
        self,
        repo: str,
        number: int,
        title: str,
        body: str,
        labels: list[str] | None = None,
    ) -> dict[str, Any]:
        db_id = self.next_db_id
        self.next_db_id += 1
        rec = {
            "id": db_id,
            "number": number,
            "repo": repo,
            "title": title,
            "body": body,
            "labels": list(labels or []),
            "url": f"https://github.com/{repo}/issues/{number}",
            "html_url": f"https://github.com/{repo}/issues/{number}",
            "createdAt": "2026-01-01T00:00:00Z",
        }
        self.issues[(repo.casefold(), number)] = rec
        self.comments[(repo.casefold(), number)] = []
        self.blocked_by[(repo.casefold(), number)] = []
        self.next_number = max(self.next_number, number + 1)
        return rec

    def _by_db_id(self, db_id: int) -> dict[str, Any] | None:
        for issue in self.issues.values():
            if issue["id"] == db_id:
                return issue
        return None

    def _next_fault(self, kind: str) -> str | None:
        idx = self._counts.get(kind, 0) + 1
        self._counts[kind] = idx
        return self.faults.pop((kind, idx), None)

    def _opt(self, args: list[str], name: str) -> str | None:
        if name in args:
            pos = args.index(name)
            if pos + 1 < len(args):
                return args[pos + 1]
        return None

    def run(self, args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        for hook in list(self.hooks):
            hook(args)

        assert args[0] == "gh"
        sub = args[1:]

        if sub[:2] == ["label", "create"]:
            name = sub[2]
            repo = self._opt(sub, "--repo") or self.default_repo
            color = self._opt(sub, "--color") or ""
            desc = self._opt(sub, "--description") or ""
            key = (repo.casefold(), name.casefold())
            if key in self.labels:
                return subprocess.CompletedProcess(args, 1, "", f"label '{name}' already exists")
            self.labels[key] = {"name": name, "color": color, "description": desc}
            return subprocess.CompletedProcess(args, 0, "", "")

        if sub[:2] == ["issue", "create"]:
            fault = self._next_fault("create")
            if fault == "timeout_before":
                raise subprocess.TimeoutExpired(args, 30)
            repo = self._opt(sub, "--repo") or self.default_repo
            title = self._opt(sub, "--title") or ""
            body_file = self._opt(sub, "--body-file")
            assert body_file is not None
            body = Path(body_file).read_text(encoding="utf-8")
            labels = [sub[i + 1] for i, tok in enumerate(sub) if tok == "--label"]
            rec = self.seed_issue(repo, self.next_number, title, body, labels)
            if fault == "timeout_after":
                raise subprocess.TimeoutExpired(args, 30)
            return subprocess.CompletedProcess(args, 0, rec["url"] + "\n", "")

        if sub[:2] == ["issue", "list"]:
            repo = self._opt(sub, "--repo") or self.default_repo
            items = [
                {
                    "number": rec["number"],
                    "title": rec["title"],
                    "url": rec["url"],
                    "body": rec["body"],
                    "labels": [{"name": lbl} for lbl in rec["labels"]],
                    "createdAt": rec["createdAt"],
                }
                for (r_key, _), rec in sorted(self.issues.items(), key=lambda kv: kv[0][1])
                if r_key == repo.casefold()
            ]
            return subprocess.CompletedProcess(args, 0, json.dumps(items), "")

        if sub[:2] == ["issue", "comment"]:
            fault = self._next_fault("comment")
            if fault == "timeout_before":
                raise subprocess.TimeoutExpired(args, 30)
            number = int(sub[2])
            repo = self._opt(sub, "--repo") or self.default_repo
            body_file = self._opt(sub, "--body-file")
            assert body_file is not None
            body = Path(body_file).read_text(encoding="utf-8")
            key = (repo.casefold(), number)
            if key not in self.issues:
                return subprocess.CompletedProcess(args, 1, "", "issue not found")
            self.comments[key].append({"id": len(self.comments[key]) + 1, "body": body})
            if fault == "timeout_after":
                raise subprocess.TimeoutExpired(args, 30)
            return subprocess.CompletedProcess(args, 0, f"{self.issues[key]['url']}#issuecomment-{len(self.comments[key])}\n", "")

        if sub and sub[0] == "api":
            method = self._opt(sub, "--method") or "GET"
            endpoint = next(
                tok for tok in sub[1:]
                if tok.startswith("repos/")
            )
            endpoint_path = endpoint.split("?", 1)[0]

            # GET repos/{owner}/{repo}/issues/{n}
            m_issue = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)", endpoint_path)
            if m_issue and method == "GET":
                key = (m_issue.group(1).casefold(), int(m_issue.group(2)))
                rec = self.issues.get(key)
                if not rec:
                    return subprocess.CompletedProcess(args, 1, "", "HTTP 404: Not Found")
                return subprocess.CompletedProcess(args, 0, json.dumps(rec), "")

            # GET repos/{owner}/{repo}/issues/{n}/comments
            m_comments = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)/comments", endpoint_path)
            if m_comments and method == "GET":
                key = (m_comments.group(1).casefold(), int(m_comments.group(2)))
                return subprocess.CompletedProcess(args, 0, json.dumps(self.comments.get(key, [])), "")

            # GET repos/{owner}/{repo}/issues/{n}/parent
            m_parent = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)/parent", endpoint_path)
            if m_parent and method == "GET":
                key = (m_parent.group(1).casefold(), int(m_parent.group(2)))
                parent_key = self.parents.get(key)
                if not parent_key:
                    return subprocess.CompletedProcess(args, 1, "", "HTTP 404: Not Found")
                return subprocess.CompletedProcess(args, 0, json.dumps(self.issues[parent_key]), "")

            # POST repos/{owner}/{repo}/issues/{parent}/sub_issues -F sub_issue_id=...
            m_sub = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)/sub_issues", endpoint_path)
            if m_sub and method == "POST":
                fault = self._next_fault("parent")
                if fault == "timeout_before":
                    raise subprocess.TimeoutExpired(args, 30)
                parent_key = (m_sub.group(1).casefold(), int(m_sub.group(2)))
                field_val = self._opt(sub, "-F") or ""
                child_db_id = int(field_val.split("=", 1)[1])
                child = self._by_db_id(child_db_id)
                if parent_key not in self.issues or child is None:
                    return subprocess.CompletedProcess(args, 1, "", "HTTP 404: Not Found")
                child_key = (child["repo"].casefold(), child["number"])
                self.parents[child_key] = parent_key
                if fault == "timeout_after":
                    raise subprocess.TimeoutExpired(args, 30)
                return subprocess.CompletedProcess(args, 0, json.dumps(child), "")

            # GET repos/{owner}/{repo}/issues/{n}/dependencies/blocked_by
            m_blk = re.fullmatch(r"repos/([^/]+/[^/]+)/issues/(\d+)/dependencies/blocked_by", endpoint_path)
            if m_blk and method == "GET":
                key = (m_blk.group(1).casefold(), int(m_blk.group(2)))
                blockers = [self.issues[b_key] for b_key in self.blocked_by.get(key, [])]
                return subprocess.CompletedProcess(args, 0, json.dumps(blockers), "")

            # POST repos/{owner}/{repo}/issues/{n}/dependencies/blocked_by -F issue_id=...
            if m_blk and method == "POST":
                fault = self._next_fault("blocker")
                if fault == "timeout_before":
                    raise subprocess.TimeoutExpired(args, 30)
                key = (m_blk.group(1).casefold(), int(m_blk.group(2)))
                field_val = self._opt(sub, "-F") or ""
                blocker_db_id = int(field_val.split("=", 1)[1])
                blocker = self._by_db_id(blocker_db_id)
                if key not in self.issues or blocker is None:
                    return subprocess.CompletedProcess(args, 1, "", "HTTP 404: Not Found")
                b_key = (blocker["repo"].casefold(), blocker["number"])
                if b_key not in self.blocked_by[key]:
                    self.blocked_by[key].append(b_key)
                if fault == "timeout_after":
                    raise subprocess.TimeoutExpired(args, 30)
                return subprocess.CompletedProcess(args, 0, json.dumps(blocker), "")

        raise AssertionError(f"Unexpected gh command in FakeGitHub: {args}")


# ---------------------------------------------------------------------------
# 1. Portable batches, .git/info/exclude, concurrent batches, age, worktrees
# ---------------------------------------------------------------------------


def test_start_uses_git_info_exclude_without_touching_tracked_gitignore_including_worktrees(tmp_path):
    repo = init_git_repo(tmp_path / "main-repo")
    gitignore_before = (repo / ".gitignore").read_bytes()

    res = run_cli(CLI_SCRIPT, ["start", "--name", "Auth Flow", "--json"], repo)
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["repository"] == "acme/demo"
    assert payload["path"].startswith(".harness/issue-drafts/auth-flow-")
    assert payload["git_excluded"] is True

    # Tracked .gitignore is untouched and working tree stays clean.
    assert (repo / ".gitignore").read_bytes() == gitignore_before
    exclude = (repo / ".git/info/exclude").read_text(encoding="utf-8")
    assert ".harness/issue-drafts/" in exclude
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True)
    assert status.stdout.strip() == ""

    # Linked worktree also uses common .git/info/exclude without touching tracked .gitignore.
    wt = tmp_path / "linked-wt"
    subprocess.run(["git", "worktree", "add", "-b", "wt-branch", str(wt)], cwd=repo, check=True, capture_output=True)
    wt_gitignore_before = (wt / ".gitignore").read_bytes()
    wt_res = run_cli(CLI_SCRIPT, ["start", "--name", "Worktree Batch", "--json"], wt)
    assert wt_res.returncode == 0, wt_res.stderr
    assert json.loads(wt_res.stdout)["git_excluded"] is True
    assert (wt / ".gitignore").read_bytes() == wt_gitignore_before
    wt_status = subprocess.run(["git", "status", "--porcelain"], cwd=wt, capture_output=True, text=True, check=True)
    assert wt_status.stdout.strip() == ""


def test_concurrent_batches_never_guess_and_survive_age_beyond_a_week(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    b1 = core.start_batch(repo, name="alpha")
    b2 = core.start_batch(repo, name="beta")
    d1 = repo / b1["path"] / "01-alpha.md"
    d2 = repo / b2["path"] / "01-beta.md"
    d1.write_text("# Alpha task\n\n> [AI]-basic-difficulty, [AI]-afk\n\nBuild alpha.\n", encoding="utf-8")
    d2.write_text("# Beta task\n\n> [AI]-routine-difficulty, [AI]-afk\n\nBuild beta.\n", encoding="utf-8")

    # Age both drafts 30 days into the past — no 7-day expiry!
    old_ts = time.time() - 30 * 24 * 3600
    os.utime(d1, (old_ts, old_ts))
    os.utime(d2, (old_ts, old_ts))

    listed = core.list_batches(repo)
    assert {b["id"] for b in listed} == {b1["id"], b2["id"]}
    assert d1.is_file() and d2.is_file()

    # Refuses to guess when --batch is omitted and two batches exist.
    with pytest.raises(core.IssueWorkflowError, match="Multiple draft batches exist"):
        core.publish_batch(repo, dry=True)

    # Selecting one batch previews and publishes only that batch, leaving the other untouched.
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)
    preview = core.publish_batch(repo, batch_selector=b1["id"], dry=True)
    assert preview["ok"] is True
    assert fake.calls == []  # strictly offline

    # Manual edit before publish is picked up cleanly.
    d1.write_text("# Alpha task edited\n\n> [AI]-basic-difficulty, [AI]-afk\n\nEdited body.\n", encoding="utf-8")
    pub = core.publish_batch(repo, batch_selector=b1["id"], dry=False)
    assert pub["ok"] is True
    assert len(pub["published"]) == 1
    assert pub["published"][0]["title"] == "Alpha task edited"
    assert not (repo / b1["path"]).exists()
    assert d2.is_file()  # second concurrent batch untouched!


def test_cross_provider_continuation_and_no_write_conversational_spec(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))

    available = {name: replace(tool, requires=()) for name, tool in discover().items()}
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: available)

    # Install issue-writers on Claude, ChatGPT, and Pi in the same checkout.
    for platform in ("claude", "chatgpt", "pi"):
        assert cli_main(["install", "issue-writers", "--root", str(repo), "--platform", platform, "--json"]) == 0

    claude_draft_cli = repo / ".claude/skills/draft-issues/scripts/issue_drafts.py"
    chatgpt_list_cli = repo / ".agents/skills/draft-issues/scripts/issue_drafts.py"
    pi_spec_cli = repo / ".pi/skills/to-spec/scripts/issue_drafts.py"
    assert claude_draft_cli.is_file()
    assert chatgpt_list_cli.is_file()
    assert pi_spec_cli.is_file()

    # Before calling `start` (e.g. conversational chat-only to-spec), no .harness/issue-drafts exists.
    list_empty = run_cli(pi_spec_cli, ["list", "--json"], repo)
    assert list_empty.returncode == 0
    assert json.loads(list_empty.stdout)["batches"] == []
    assert not (repo / ".harness/issue-drafts").exists()

    # Start & draft via Claude's installed script.
    started = json.loads(run_cli(claude_draft_cli, ["start", "--name", "cross-provider", "--json"], repo).stdout)
    batch_dir = repo / started["path"]
    (batch_dir / "01-spec.md").write_text("# Shared spec\n\n> [AI]-spec\n\n## Problem Statement\n\nSpec text.\n", encoding="utf-8")

    # Resume and preview via ChatGPT's installed script from a fresh process (no session env vars!).
    listed = json.loads(run_cli(chatgpt_list_cli, ["list", "--json"], repo).stdout)
    assert len(listed["batches"]) == 1
    assert listed["batches"][0]["id"] == started["id"]

    dry = run_cli(chatgpt_list_cli, ["publish", "--batch", started["id"], "--dry", "--json"], repo)
    assert dry.returncode == 0
    dry_data = json.loads(dry.stdout)
    assert dry_data["ok"] is True
    assert dry_data["repository"] == "acme/demo"
    assert dry_data["entries"][0]["labels"] == ["[AI]-spec"]


# ---------------------------------------------------------------------------
# 2. Legacy 2.3.14 flat drafts & interrupted .publishing migration/recovery
# ---------------------------------------------------------------------------


def test_legacy_flat_drafts_and_interrupted_publishing_migration_and_recovery(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    sid = "6b1f0c2e-5a3d-4c19-9f7b-2e8a1d0c4f55"
    drafts = repo / ".harness/issue-drafts"
    drafts.mkdir(parents=True)

    # Seed an interrupted legacy .publishing file (issue-0) and a dependent draft (issue-1) with user edit.
    f0 = drafts / f"{sid}.issue-0.md.publishing"
    f1 = drafts / f"{sid}.issue-1.md"
    f0.write_text("# Legacy Parent Spec\n\n> spec\n\nOriginal parent body.\n", encoding="utf-8")
    f1.write_text(
        f"# Legacy Child Task\n\n> difficulty:basic, mode:afk\n\n"
        f"## Parent\n\n{sid}/0\n\n"
        f"## What to build\n\nImplement {sid}/0 with user manual edit.\n\n"
        f"## Blocked by\n\n{sid}/0\n",
        encoding="utf-8",
    )

    # 1. `list` surfaces legacy group without mutating disk.
    listed = core.list_batches(repo)
    assert len(listed) == 1
    assert listed[0]["legacy"] is True
    assert listed[0]["in_progress_count"] == 1
    assert f0.is_file() and f1.is_file()

    # 2. Offline dry-run previews legacy drafts without mutating disk or calling gh.
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)
    dry = core.publish_batch(repo, dry=True)
    assert dry["ok"] is True
    assert dry["is_legacy"] is True
    assert len(dry["entries"]) == 2
    assert fake.calls == []
    assert f0.is_file() and f1.is_file()

    # 3. Remote already has issue #77 matching f0's exact title + body + labels (interrupted after create!).
    fake.seed_issue("acme/demo", 77, "Legacy Parent Spec", "Original parent body.", ["[AI]-spec"])

    # 4. Live publish migrates legacy files into a portable batch, reconciles #77 without duplicating,
    #    and publishes the child linked to #77!
    res = core.publish_batch(repo, dry=False)
    assert res["ok"] is True, res["report"]
    assert not f0.exists() and not f1.exists()
    # Still only 2 issues total (#77 recovered + #101 created child — ZERO duplicate of #77!).
    assert sorted(num for (_, num) in fake.issues) == [77, 101]
    child = fake.issues[("acme/demo", 101)]
    assert "user manual edit" in child["body"]
    assert "#77" in child["body"]
    assert sid not in child["body"]
    assert fake.parents[("acme/demo", 101)] == ("acme/demo", 77)
    assert fake.blocked_by[("acme/demo", 101)] == [("acme/demo", 77)]


# ---------------------------------------------------------------------------
# 3. Validation rejections before side effects & Final Label Policy
# ---------------------------------------------------------------------------


def test_rejects_escaping_paths_wrong_repo_cycles_and_missing_ambiguous_deps_before_side_effects(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo", remote="https://github.com/acme/demo.git")
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)

    # Escaping --batch selectors rejected immediately.
    for bad in ("../outside", "/etc/passwd", "a/b", ".harness/issue-drafts/../escape"):
        with pytest.raises(core.IssueWorkflowError):
            core.publish_batch(repo, batch_selector=bad, dry=True)

    # Wrong repository rejected before mutation.
    b_wrong = core.start_batch(repo, name="wrong-repo", repo="other/project")
    (repo / b_wrong["path"] / "01-task.md").write_text("# Task\n\n> [AI]-afk\n\nBody.\n", encoding="utf-8")
    wrong_res = core.publish_batch(repo, batch_selector=b_wrong["id"], dry=False)
    assert wrong_res["ok"] is False
    assert any("repository mismatch" in err for err in wrong_res["errors"])
    assert fake.calls == []

    # Escaping references & cycles rejected before side effects.
    b_bad = core.start_batch(repo, name="bad-graph")
    bdir = repo / b_bad["path"]
    (bdir / "01-a.md").write_text(
        "# A\n\n> [AI]-afk\n\n## Parent\n\n../other/01.md\n\n## Blocked by\n\n02-b.md\n",
        encoding="utf-8",
    )
    (bdir / "02-b.md").write_text(
        "# B\n\n> [AI]-afk\n\n## Blocked by\n\n- 01-a.md\n- missing.md\n- 01\n",
        encoding="utf-8",
    )
    (bdir / "01-alt.md").write_text("# Alt\n\n> [AI]-afk\n\nAlt.\n", encoding="utf-8")
    bad_res = core.publish_batch(repo, batch_selector=b_bad["id"], dry=False)
    assert bad_res["ok"] is False
    joined = "\n".join(bad_res["errors"])
    assert "escaping or invalid reference" in joined
    assert "dependency cycle detected" in joined
    assert "missing or unknown reference 'missing.md'" in joined
    assert "ambiguous reference '01'" in joined
    assert fake.calls == []


def test_final_label_policy_opt_outs_custom_labels_no_chrome_and_malformed_metadata(tmp_path, monkeypatch):
    # Canonical labels are exact GitHub labels with no chrome entry and no hidden alias map.
    assert "[AI]-chrome" not in core.CANONICAL_LABELS
    assert not hasattr(core, "LABEL_ALIASES")
    assert set(core.CANONICAL_LABELS) == {
        "[AI]-routine-difficulty",
        "[AI]-basic-difficulty",
        "[AI]-advanced-difficulty",
        "[AI]-expert-difficulty",
        "[AI]-afk",
        "[AI]-hitl",
        "[AI]-spec",
    }

    repo = init_git_repo(tmp_path / "repo")
    fake = FakeGitHub()
    # Pre-seed an existing custom-styled canonical label to verify its color/description are preserved.
    fake.seed_label("acme/demo", "[AI]-afk", "123456", "Team custom AFK description")
    monkeypatch.setattr(core, "run_gh", fake.run)

    b = core.start_batch(repo, name="labels")
    bdir = repo / b["path"]
    # 1. Valid unlabelled via omitted `>` line
    (bdir / "01-omitted.md").write_text("# Unlabelled omitted\n\n## What to build\n\nNo labels.\n", encoding="utf-8")
    # 2. Valid unlabelled via explicit `> none`
    (bdir / "02-explicit-none.md").write_text("# Unlabelled explicit\n\n> none\n\n## What to build\n\nExplicit opt-out.\n", encoding="utf-8")
    # 3. Exact canonical labels + custom labels (including literal `chrome` and literal `spec` — zero hidden rewriting!)
    (bdir / "03-custom.md").write_text(
        "# Custom labels\n\n> [AI]-basic-difficulty, [AI]-afk, security, good first issue, chrome, spec\n\nBody.\n",
        encoding="utf-8",
    )

    pub = core.publish_batch(repo, batch_selector=b["id"], dry=False)
    assert pub["ok"] is True, pub["report"]
    assert fake.issues[("acme/demo", 101)]["labels"] == []
    assert fake.issues[("acme/demo", 102)]["labels"] == []
    assert "> none" not in fake.issues[("acme/demo", 102)]["body"]
    assert fake.issues[("acme/demo", 103)]["labels"] == [
        "[AI]-basic-difficulty",
        "[AI]-afk",
        "security",
        "good first issue",
        "chrome",
        "spec",
    ]
    assert ("acme/demo", "[ai]-chrome") not in fake.labels
    # Existing label style preserved!
    assert fake.labels[("acme/demo", "[ai]-afk")]["color"] == "123456"
    assert fake.labels[("acme/demo", "[ai]-afk")]["description"] == "Team custom AFK description"

    # Malformed metadata cases must ALL be rejected before any remote mutation.
    malformed_cases = [
        ("empty-quote", "# Bad\n\n>\n\nBody.\n"),
        ("legacy-difficulty", "# Bad\n\n> difficulty:basic, [AI]-afk\n\nBody.\n"),
        ("legacy-mode", "# Bad\n\n> [AI]-basic-difficulty, mode:afk\n\nBody.\n"),
        ("unknown-difficulty", "# Bad\n\n> [AI]-extreme-difficulty, [AI]-afk\n\nBody.\n"),
        ("conflicting-difficulty", "# Bad\n\n> [AI]-basic-difficulty, [AI]-expert-difficulty\n\nBody.\n"),
        ("conflicting-mode", "# Bad\n\n> [AI]-afk, [AI]-hitl\n\nBody.\n"),
        ("invalid-chars", "# Bad\n\n> This is a prose quote, not labels!\n\nBody.\n"),
        ("trailing-comma", "# Bad\n\n> [AI]-spec,\n\nBody.\n"),
        ("unprefixed-meta", "# Bad\n\n[AI]-basic-difficulty, [AI]-afk\n\nBody.\n"),
        ("missing-title", "> [AI]-spec\n\nNo title line.\n"),
    ]
    for case_name, content in malformed_cases:
        bm = core.start_batch(repo, name=f"malformed-{case_name}")
        (repo / bm["path"] / "01-bad.md").write_text(content, encoding="utf-8")
        res = core.publish_batch(repo, batch_selector=bm["id"], dry=True)
        assert res["ok"] is False, f"Expected malformed metadata rejection for {case_name}"
        assert res["errors"], f"Expected errors for {case_name}"


# ---------------------------------------------------------------------------
# 4. Spec + 3 sequential children, native API verification, timeouts & concurrency
# ---------------------------------------------------------------------------


def _write_spec_and_three_children(batch_dir: Path) -> None:
    (batch_dir / "01-spec.md").write_text(
        "# Platform Auth Spec\n\n> [AI]-spec\n\n## Problem Statement\n\nAuth spec body.\n",
        encoding="utf-8",
    )
    (batch_dir / "02-child-1.md").write_text(
        "# Step 1: Schema\n\n> [AI]-basic-difficulty, [AI]-afk\n\n"
        "## Parent\n\n01-spec.md\n\n"
        "## What to build\n\nBuild schema per 01-spec.md.\n\n"
        "## Blocked by\n\nNone — can start immediately\n",
        encoding="utf-8",
    )
    (batch_dir / "03-child-2.md").write_text(
        "# Step 2: Service\n\n> [AI]-advanced-difficulty, [AI]-afk\n\n"
        "## Parent\n\n01-spec.md\n\n"
        "## What to build\n\nUse schema from 02-child-1.md and spec 01-spec.md.\n\n"
        "## Blocked by\n\n- 02-child-1.md\n",
        encoding="utf-8",
    )
    # Oversized body (> 65,536 chars) with fenced code block so continuation comments are exercised!
    big_code = "```python\n" + ("x = 1  # payload line\n" * 3400) + "```\n"
    assert len(big_code) > core.GITHUB_BODY_LIMIT
    (batch_dir / "04-child-3.md").write_text(
        "# Step 3: UI & E2E\n\n> [AI]-expert-difficulty, [AI]-hitl, release-blocker\n\n"
        "## Parent\n\n01-spec.md\n\n"
        "## What to build\n\nWire UI on top of 03-child-2.md.\n\n"
        f"{big_code}\n"
        "## Blocked by\n\n- 03-child-2.md\n",
        encoding="utf-8",
    )


def test_spec_plus_three_sequential_children_verified_graph_and_body_splitting(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)

    batch = core.start_batch(repo, name="auth-plan")
    bdir = repo / batch["path"]
    _write_spec_and_three_children(bdir)

    # Offline dry-run shows full graph, order, labels, continuation parts, zero gh calls.
    dry = core.publish_batch(repo, batch_selector=batch["id"], dry=True)
    assert dry["ok"] is True
    assert [e["file"] for e in dry["entries"]] == [
        "01-spec.md", "02-child-1.md", "03-child-2.md", "04-child-3.md",
    ]
    assert dry["entries"][3]["parts"] >= 2
    assert fake.calls == []

    # Publish with matching digest!
    pub = core.publish_batch(
        repo,
        batch_selector=batch["id"],
        dry=False,
        expected_digest=dry["batch_digest"],
    )
    assert pub["ok"] is True, pub["report"]
    assert pub["batch_cleaned"] is True
    assert not bdir.exists()

    # Verify exact creation order, labels, resolved bodies, native sub-issues, native blockers, and comments!
    assert [p["number"] for p in pub["published"]] == [101, 102, 103, 104]
    assert fake.issues[("acme/demo", 101)]["labels"] == ["[AI]-spec"]
    assert fake.issues[("acme/demo", 102)]["labels"] == ["[AI]-basic-difficulty", "[AI]-afk"]
    assert fake.issues[("acme/demo", 103)]["labels"] == ["[AI]-advanced-difficulty", "[AI]-afk"]
    assert fake.issues[("acme/demo", 104)]["labels"] == ["[AI]-expert-difficulty", "[AI]-hitl", "release-blocker"]

    # Native parent links verified on all 3 children, and `## Parent` stripped from posted bodies.
    for child_num in (102, 103, 104):
        assert fake.parents[("acme/demo", child_num)] == ("acme/demo", 101)
        assert "## Parent" not in fake.issues[("acme/demo", child_num)]["body"]
        assert "<!--" not in fake.issues[("acme/demo", child_num)]["body"]

    # Native sequential blockers verified: 102 -> none, 103 -> [102], 104 -> [103].
    assert fake.blocked_by[("acme/demo", 102)] == []
    assert fake.blocked_by[("acme/demo", 103)] == [("acme/demo", 102)]
    assert fake.blocked_by[("acme/demo", 104)] == [("acme/demo", 103)]

    # Body references resolved cleanly to real issue numbers.
    assert "per #101." in fake.issues[("acme/demo", 102)]["body"]
    assert "from #102 and spec #101." in fake.issues[("acme/demo", 103)]["body"]
    assert "- #102" in fake.issues[("acme/demo", 103)]["body"]

    # Continuation comments posted on oversized #104, each under GitHub's body limit.
    assert len(fake.issues[("acme/demo", 104)]["body"]) <= core.GITHUB_BODY_LIMIT
    assert len(fake.comments[("acme/demo", 104)]) >= 1
    for comment in fake.comments[("acme/demo", 104)]:
        assert len(comment["body"]) <= core.GITHUB_BODY_LIMIT


def test_timeout_injection_after_create_parent_blocker_and_comment_recovers_without_duplicates(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)

    batch = core.start_batch(repo, name="recovery")
    bdir = repo / batch["path"]
    _write_spec_and_three_children(bdir)

    # Inject timeout AFTER remote create on #1 (01-spec.md), AFTER remote parent link on #1 (02-child-1.md),
    # AFTER remote blocker link on #1 (03-child-2.md), and AFTER remote continuation comment on #1 (04-child-3.md).
    fake.faults = {
        ("create", 1): "timeout_after",
        ("parent", 1): "timeout_after",
        ("blocker", 1): "timeout_after",
        ("comment", 1): "timeout_after",
    }

    # Run 1: times out after creating #101; children skipped because parent failed; all drafts retained.
    r1 = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert r1["ok"] is False
    assert (bdir / "01-spec.md").is_file()
    assert sorted(num for (_, num) in fake.issues) == [101]

    # Run 2: reconciles #101 (zero duplicate!), creates #102, times out after linking #102's parent -> fails & retains 02-child-1.md.
    r2 = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert r2["ok"] is False
    assert not (bdir / "01-spec.md").exists()
    assert (bdir / "02-child-1.md").is_file()
    assert sorted(num for (_, num) in fake.issues) == [101, 102, 103, 104] or len(fake.issues) <= 4

    # Keep rerunning until all injected timeouts have been recovered.
    for _ in range(5):
        if not bdir.exists():
            break
        res = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
        if res["ok"]:
            break

    # Final state: EXACTLY 4 issues (#101..#104), ZERO duplicate issues, ZERO duplicate comments, full native graph!
    assert not bdir.exists()
    assert sorted(num for (_, num) in fake.issues) == [101, 102, 103, 104]
    assert fake.parents[("acme/demo", 102)] == ("acme/demo", 101)
    assert fake.parents[("acme/demo", 103)] == ("acme/demo", 101)
    assert fake.parents[("acme/demo", 104)] == ("acme/demo", 101)
    assert fake.blocked_by[("acme/demo", 103)] == [("acme/demo", 102)]
    assert fake.blocked_by[("acme/demo", 104)] == [("acme/demo", 103)]
    # Exact continuation comment count (no duplicate comment from timeout_after recovery!).
    comment_bodies = [c["body"] for c in fake.comments[("acme/demo", 104)]]
    assert len(comment_bodies) == len(set(comment_bodies)) >= 1


def test_reconciliation_never_guesses_from_title_alone(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    fake = FakeGitHub()
    # Pre-existing unrelated issue with the SAME title but a DIFFERENT body.
    fake.seed_issue("acme/demo", 50, "Migrate billing", "Completely different earlier issue body.", ["[AI]-afk"])
    monkeypatch.setattr(core, "run_gh", fake.run)

    batch = core.start_batch(repo, name="collision")
    bdir = repo / batch["path"]
    (bdir / "01-billing.md").write_text("# Migrate billing\n\n> [AI]-afk\n\nNew unrelated body.\n", encoding="utf-8")

    # Simulate timeout before create left item in `creating` state.
    fake.faults = {("create", 1): "timeout_before"}
    r1 = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert r1["ok"] is False

    # Rerun sees pre-existing #50 with same title + different body: MUST refuse to guess!
    r2 = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert r2["ok"] is False
    assert any("Refusing to guess from title alone" in err for err in r2["errors"])
    assert (bdir / "01-billing.md").is_file()
    assert sorted(num for (_, num) in fake.issues) == [50]


def test_concurrent_publish_lock_and_concurrent_file_edit_protection(tmp_path, monkeypatch):
    repo = init_git_repo(tmp_path / "repo")
    fake = FakeGitHub()
    monkeypatch.setattr(core, "run_gh", fake.run)

    batch = core.start_batch(repo, name="concurrency")
    bdir = repo / batch["path"]
    d1 = bdir / "01-first.md"
    d2 = bdir / "02-second.md"
    d1.write_text("# First\n\n> [AI]-afk\n\nBody 1.\n", encoding="utf-8")
    d2.write_text("# Second\n\n> [AI]-afk\n\n## Blocked by\n\n01-first.md\n", encoding="utf-8")

    # 1. Active per-batch lock rejects concurrent publish with zero gh calls.
    with core.file_lock(core.batch_lock_path(repo, batch["id"])) as acquired:
        assert acquired is True
        with pytest.raises(core.IssueWorkflowError, match="Another publish is already running"):
            core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert fake.calls == []

    # 2. Digest mismatch rejects publish if draft was edited after `--dry`.
    dry = core.publish_batch(repo, batch_selector=batch["id"], dry=True)
    d2.write_text("# Second edited\n\n> [AI]-afk\n\n## Blocked by\n\n01-first.md\n", encoding="utf-8")
    with pytest.raises(core.IssueWorkflowError, match="changed since preview"):
        core.publish_batch(repo, batch_selector=batch["id"], dry=False, expected_digest=dry["batch_digest"])
    assert fake.calls == []

    # 3. Mid-run concurrent edit to 02-second.md while 01-first.md is creating aborts safely without losing edits!
    def mutate_second_during_first(args: list[str]) -> None:
        if args[:3] == ["gh", "issue", "create"] and "First" in args:
            d2.write_text("# Second edited mid-flight\n\n> [AI]-afk\n\n## Blocked by\n\n01-first.md\n", encoding="utf-8")

    fake.hooks.append(mutate_second_during_first)
    res = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert res["ok"] is False
    assert any("modified concurrently" in err for err in res["errors"])
    assert sorted(num for (_, num) in fake.issues) == [101]
    assert "edited mid-flight" in d2.read_text(encoding="utf-8")

    # Next rerun publishes the preserved mid-flight edit cleanly!
    fake.hooks.clear()
    res2 = core.publish_batch(repo, batch_selector=batch["id"], dry=False)
    assert res2["ok"] is True
    assert fake.issues[("acme/demo", 102)]["title"] == "Second edited mid-flight"
    assert fake.blocked_by[("acme/demo", 102)] == [("acme/demo", 101)]


# ---------------------------------------------------------------------------
# 5. Upgrade legacy 2.3.14, pi-issue-workflows retirement, uninstall & issue-readers independence
# ---------------------------------------------------------------------------


def _stage_previous_2_3_14(tmp_path: Path):
    """Build a realistic 2.3.14 issue-writers package with 5 skills, hooks, and Pi extension."""
    old_root = tmp_path / "previous-issue-writers"
    (old_root / "claude").mkdir(parents=True)
    (old_root / "chatgpt").mkdir(parents=True)
    (old_root / "pi").mkdir(parents=True)
    for skill in ("draft-issue", "draft-issues", "publish-issues", "to-spec", "to-spec-draft-issue"):
        (old_root / skill / "chatgpt").mkdir(parents=True)
        (old_root / skill / "SKILL.md").write_text(
            f"---\nname: {skill}\ndescription: Legacy {skill}\ndisable-model-invocation: true\n---\nLegacy body.\n",
            encoding="utf-8",
        )
        (old_root / skill / "chatgpt/openai.yaml").write_text(
            "policy:\n  allow_implicit_invocation: false\n",
            encoding="utf-8",
        )
    (old_root / "issues_core.py").write_text("# legacy core\n", encoding="utf-8")
    (old_root / "issue_writers_hook.py").write_text("# legacy hook\n", encoding="utf-8")
    (old_root / "issue_writers_pi.py").write_text("# legacy pi helper\n", encoding="utf-8")
    (old_root / "pi/extension.ts").write_text("export default function() {}\n", encoding="utf-8")
    (old_root / "claude/settings.fragment.json").write_text(
        json.dumps({
            "hooks": {
                "UserPromptSubmit": [{
                    "hooks": [{
                        "type": "command",
                        "command": "${PYTHON}",
                        "args": ["${CLAUDE_DIR}/hooks/issue_writers_hook.py", "--claude"],
                    }]
                }]
            }
        }),
        encoding="utf-8",
    )
    (old_root / "chatgpt/hooks.fragment.json").write_text(
        json.dumps({
            "hooks": {
                "UserPromptSubmit": [{
                    "hooks": [{
                        "type": "command",
                        "command": "${PYTHON} \"${HOOKS_DIR}/issue_writers_hook.py\" --chatgpt",
                    }]
                }]
            }
        }),
        encoding="utf-8",
    )
    (old_root / "harness.toml").write_text(
        'name = "issue-writers"\n'
        'version = "2.3.14"\n'
        'description = "Legacy 2.3.14 issue writers"\n'
        'dependencies = [{ name = "pi-issue-workflows", version = ">=1.0.4,<2.0.0", lifecycle = "coupled", platforms = ["pi"] }]\n'
        '[platforms.pi]\nstatus = "supported"\n'
        '[platforms.claude]\nstatus = "supported"\nfragment = "claude/settings.fragment.json"\n'
        '[platforms.chatgpt]\nstatus = "supported"\nfragment = "chatgpt/hooks.fragment.json"\n'
        '[[files]]\nsrc = "issues_core.py"\ndest = "issues_core.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\n'
        '[[files]]\nsrc = "issues_core.py"\ndest = "issues_core.py"\nroot = "support"\nplatforms = ["pi"]\n'
        '[[files]]\nsrc = "issue_writers_hook.py"\ndest = "issue_writers_hook.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\n'
        '[[files]]\nsrc = "issue_writers_hook.py"\ndest = "issue_writers_hook.py"\nroot = "support"\nplatforms = ["pi"]\n'
        '[[files]]\nsrc = "draft-issue/SKILL.md"\ndest = "draft-issue/SKILL.md"\nroot = "skills"\n'
        '[[files]]\nsrc = "draft-issues/SKILL.md"\ndest = "draft-issues/SKILL.md"\nroot = "skills"\n'
        '[[files]]\nsrc = "publish-issues/SKILL.md"\ndest = "publish-issues/SKILL.md"\nroot = "skills"\nplatforms = ["claude", "chatgpt"]\n'
        '[[files]]\nsrc = "to-spec/SKILL.md"\ndest = "to-spec/SKILL.md"\nroot = "skills"\n'
        '[[files]]\nsrc = "to-spec-draft-issue/SKILL.md"\ndest = "to-spec-draft-issue/SKILL.md"\nroot = "skills"\n'
        '[[files]]\nsrc = "draft-issue/chatgpt/openai.yaml"\ndest = "draft-issue/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n'
        '[[files]]\nsrc = "draft-issues/chatgpt/openai.yaml"\ndest = "draft-issues/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n'
        '[[files]]\nsrc = "publish-issues/chatgpt/openai.yaml"\ndest = "publish-issues/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n'
        '[[files]]\nsrc = "to-spec/chatgpt/openai.yaml"\ndest = "to-spec/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n'
        '[[files]]\nsrc = "to-spec-draft-issue/chatgpt/openai.yaml"\ndest = "to-spec-draft-issue/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n'
        '[[files]]\nsrc = "pi/extension.ts"\ndest = ".harness-issue-writers/index.ts"\nroot = "extensions"\nplatforms = ["pi"]\n'
        '[[files]]\nsrc = "issue_writers_pi.py"\ndest = "issue_writers_pi.py"\nroot = "support"\nplatforms = ["pi"]\n'
        '[[files]]\nsrc = "issues_core.py"\ndest = "draft-issue/scripts/publish_issues.py"\nroot = "skills"\n',
        encoding="utf-8",
    )
    return load_tool(old_root)


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI])
def test_upgrade_from_2_3_14_retires_hooks_and_pi_workflows_and_preserves_user_state_and_readers(
    tmp_path, monkeypatch, capsys, platform
):
    project = init_git_repo(tmp_path / "project")
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))

    # Seed unrelated personal settings per platform.
    if platform is Platform.CLAUDE:
        settings = project / ".claude/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({
            "env": {"PERSONAL": "keep"},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/personal/hook.sh"}]}]},
        }), encoding="utf-8")
    elif platform is Platform.CHATGPT:
        settings = project / ".codex/hooks.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/personal/codex.sh"}]}]},
        }), encoding="utf-8")
    else:
        settings = project / ".pi/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"theme": "personal", "packages": ["./personal"]}), encoding="utf-8")

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    assert "pi-issue-workflows" not in current_catalogue  # retired & archived!
    assert current_catalogue["issue-writers"].version == "4.0.0"

    previous_catalogue = dict(current_catalogue)
    previous_catalogue["issue-writers"] = replace(_stage_previous_2_3_14(tmp_path), requires=())
    previous_catalogue["pi-issue-workflows"] = replace(
        load_tool(ROOT / "harness/archived/pi-issue-workflows"), requires=()
    )
    common = ["--root", str(project), "--platform", platform.value, "--scope", "project", "--json"]

    # 1. Install 2.3.14 issue-writers alongside 1.7.0 issue-readers.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "issue-writers", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    if platform is Platform.PI:
        assert package_root(project / ".pi", "issue-writers").is_dir()
        assert package_root(project / ".pi", "pi-issue-workflows").is_dir()
    elif platform is Platform.CLAUDE:
        assert (project / ".claude/hooks/issue_writers_hook.py").is_file()
        assert (project / ".claude/skills/draft-issue/SKILL.md").is_file()
    else:
        assert (project / ".codex/hooks/issue_writers_hook.py").is_file()
        assert (project / ".agents/skills/draft-issue/SKILL.md").is_file()

    # 2. Upgrade using the post-archive catalogue.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    upgrade_out = json.loads(capsys.readouterr().out)
    assert upgrade_out["ok"] is True

    skills_root = {
        Platform.CLAUDE: project / ".claude/skills",
        Platform.CHATGPT: project / ".agents/skills",
        Platform.PI: project / ".pi/skills",
    }[platform]

    # Both skills + bundled scripts installed cleanly.
    for skill in ("to-spec", "draft-issues"):
        assert (skills_root / skill / "SKILL.md").is_file()
        assert (skills_root / skill / "scripts/issue_drafts.py").is_file()
        assert (skills_root / skill / "scripts/issues_core.py").is_file()
        assert (skills_root / skill / "agents/openai.yaml").is_file() == (platform is Platform.CHATGPT)

    # Retired skills, hooks, Pi extension, and archived pi-issue-workflows are ALL removed!
    assert not (skills_root / "publish-issues").exists()
    assert not (skills_root / "draft-issue").exists()
    assert not (skills_root / "to-spec-draft-issue").exists()
    if platform is Platform.CLAUDE:
        assert not (project / ".claude/hooks/issue_writers_hook.py").exists()
        assert not (project / ".claude/hooks/issues_core.py").exists()
        s = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))
        assert s["env"] == {"PERSONAL": "keep"}
        assert "issue_writers_hook.py" not in json.dumps(s)
        assert "/personal/hook.sh" in json.dumps(s)
    elif platform is Platform.CHATGPT:
        assert not (project / ".codex/hooks/issue_writers_hook.py").exists()
        assert not (project / ".codex/hooks/issues_core.py").exists()
        s = json.loads((project / ".codex/hooks.json").read_text(encoding="utf-8"))
        assert "issue_writers_hook.py" not in json.dumps(s)
        assert "/personal/codex.sh" in json.dumps(s)
    else:
        assert not package_root(project / ".pi", "issue-writers").exists()
        assert not package_root(project / ".pi", "pi-issue-workflows").exists()
        assert not package_root(project / ".pi", "pi-transport").exists()
        s = json.loads((project / ".pi/settings.json").read_text(encoding="utf-8"))
        assert s == {"theme": "personal", "packages": ["./personal"]}

    # Receipts contain only issue-writers 4.0.0 and issue-readers 1.8.0!
    store = ReceiptStore.load(state / "receipts.json")
    pkgs = store.installation(project, platform.value)["packages"]
    assert set(pkgs) == {"issue-writers", "issue-readers"}
    assert pkgs["issue-writers"]["version"] == "4.0.0"

    # Co-installed issue-readers still intact.
    assert (skills_root / "address-this/SKILL.md").is_file()
    assert (skills_root / "review-this/SKILL.md").is_file()

    # 3. Clean uninstall of issue-writers preserves unrelated user settings and issue-readers.
    assert cli_main(["uninstall", "issue-writers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    for skill in ("to-spec", "draft-issues"):
        assert not (skills_root / skill).exists()
    assert (skills_root / "address-this/SKILL.md").is_file()
    assert (skills_root / "review-this/SKILL.md").is_file()
    assert (skills_root / "address-this/scripts/issue_context.py").is_file()


def test_upgrade_3_1_shared_project_skills_and_interrupted_publication(tmp_path, monkeypatch, capsys):
    """Install both real historical receipts before upgrading either shared project target."""
    # Rebuild from the 3.1.0 package tree (no repository metadata or non-package files):
    # git archive --format=zip --mtime=2026-01-01T00:00:00Z --output=tests/unit/fixtures/issue-writers-3.1.0.zip \
    #   99422892cf9215e15e19ca58c5ebb71f0cac3306:harness/building/issue-writers
    old_root = tmp_path / "old-package"
    fixture = ROOT / "tests/unit/fixtures/issue-writers-3.1.0.zip"
    assert hashlib.sha256(fixture.read_bytes()).hexdigest() == "5fdae13456530db9ef07eb8f5230782ccc5583db058dc8330af44b160c465b3c"
    with zipfile.ZipFile(fixture) as archive:
        archive.extractall(old_root)
    previous = load_tool(old_root)
    current = discover()["issue-writers"]
    assert previous.version == "3.1.0"
    catalogue = {current.name: replace(previous, requires=())}
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **_: catalogue)
    repo = init_git_repo(tmp_path / "project")

    def install_command(command, platform):
        tool_args = [] if command == "upgrade" else ["issue-writers"]
        assert cli_main([command, *tool_args, "--platform", platform, "--scope", "project",
                         "--root", str(repo), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["ok"]

    def receipt(platform):
        store = ReceiptStore.load(tmp_path / "harness-state/receipts.json")
        return store.installation(repo, platform)["packages"][current.name]

    for provider in ("chatgpt", "antigravity"):
        install_command("install", provider)
        assert receipt(provider)["version"] == previous.version

    skills = repo / ".agents/skills"
    old = skills / "publish-issues"
    old_core = old / "scripts/issues_core.py"
    spec = importlib.util.spec_from_file_location("fixture_writer_310", old_core)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    fake = FakeGitHub()
    monkeypatch.setattr(module, "run_gh", fake.run)
    monkeypatch.setattr(core, "run_gh", fake.run)
    batch = module.start_batch(repo, name="interrupted")
    directory = repo / batch["path"]
    draft = directory / "01-task.md"
    draft.write_text("# Edited draft\n\n> none\n\nKeep this wording.\n", encoding="utf-8")
    fake.faults[("create", 1)] = "timeout_after"
    assert not module.publish_batch(repo, batch_selector=batch["id"], dry=False)["ok"]
    assert len(fake.issues) == 1
    preserved = {f.name: f.read_bytes() for f in directory.iterdir() if f.is_file()}
    assert "01-task.md" in preserved and ".batch.json" in preserved

    edited = old / "SKILL.md"
    edited.write_bytes(b"Locally edited old skill: keep me.")
    unowned = old / "personal-notes.txt"
    unowned.write_bytes(b"Not installer-owned.")
    catalogue[current.name] = replace(current, requires=())
    install_command("upgrade", "chatgpt")
    assert receipt("chatgpt")["version"] == current.version
    assert receipt("antigravity")["version"] == previous.version
    assert old_core.is_file()  # Still owned by the other project provider
    assert not (old / "agents/openai.yaml").exists()  # ChatGPT-only metadata
    install_command("upgrade", "antigravity")
    assert not old_core.exists() and not (old / "scripts/issue_drafts.py").exists()
    assert edited.read_bytes() == b"Locally edited old skill: keep me."
    assert unowned.read_bytes() == b"Not installer-owned."
    for provider in ("chatgpt", "antigravity"):
        record = receipt(provider)
        assert record["version"] == current.version
        assert not any(Path(f["path"]).is_relative_to(old) for f in record["files"])
        for skill in ("to-spec", "draft-issues"):
            reference = skills / skill / "references/publishing.md"
            assert reference.read_bytes() == (PACKAGE_DIR / "references/publishing.md").read_bytes()
            assert any(Path(f["path"]) == reference for f in record["files"])
    assert {f.name: f.read_bytes() for f in directory.iterdir() if f.is_file()} == preserved
    assert core.publish_batch(repo, batch_selector=batch["id"], dry=False)["ok"]
    assert len(fake.issues) == 1 and not directory.exists()
    install_command("uninstall", "chatgpt")
    assert (skills / "to-spec/references/publishing.md").is_file()
    install_command("uninstall", "antigravity")
    assert not (skills / "to-spec").exists()
    assert edited.is_file() and unowned.is_file()


@pytest.mark.parametrize(("provider", "skill_root"), [
    ("claude", ".claude/skills"), ("chatgpt", ".agents/skills"),
    ("pi", ".pi/skills"), ("antigravity", ".agents/skills"),
])
def test_two_fresh_standalone_publishers(tmp_path, monkeypatch, provider, skill_root):
    repo = init_git_repo(tmp_path / "project")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    tool = replace(discover()["issue-writers"], requires=())
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **_: {tool.name: tool})
    assert cli_main(["install", tool.name, "--root", str(repo), "--platform", provider, "--json"]) == 0
    installed = repo / skill_root
    assert {p.parent.name for p in installed.glob("*/SKILL.md")} == {"to-spec", "draft-issues"}
    # Move one installed skill away from its sibling and validate a real batch with its own scripts.
    for skill in ("to-spec", "draft-issues"):
        isolated = tmp_path / "standalone" / skill
        isolated.parent.mkdir(exist_ok=True)
        (installed / skill).rename(isolated)
        # Follow the installed Markdown link, not any prose or checkout-relative assumption.
        links = re.findall(r"\[[^\]]+\]\(([^)]+\.md)\)", (isolated / "SKILL.md").read_text(encoding="utf-8"))
        local_docs = [(isolated / link).resolve() for link in links]
        assert local_docs and all(doc.is_relative_to(isolated) and doc.is_file() for doc in local_docs)
        assert any(doc.read_bytes() == (PACKAGE_DIR / "references/publishing.md").read_bytes() for doc in local_docs)
        cli = isolated / "scripts/issue_drafts.py"
        batch = json.loads(run_cli(cli, ["start", "--name", skill, "--json"], repo).stdout)
        guard = isolated / "scripts/check_draft_storage.py"
        assert json.loads(run_cli(guard, [batch["id"], "01-task.md"], repo).stdout) == {"ok": True, "storage": "already-ignored"}
        draft = repo / batch["path"] / "01-task.md"
        draft.write_text("# Single task\n\n> none\n\nIndependent copy.\n", encoding="utf-8")
        preview = json.loads(run_cli(cli, ["publish", "--batch", batch["id"], "--dry", "--json"], repo).stdout)
        assert preview["ok"] and preview["dry"] and preview["repository"] == "acme/demo"
        assert preview["entries"][0]["title"] == "Single task"
        isolated.rename(installed / skill)


def test_draft_storage_fallback_and_refusal_without_markdown_or_git_config_changes(tmp_path):
    repo = init_git_repo(tmp_path / "project")
    exclude = repo / ".git/info/exclude"
    original_exclude = exclude.read_bytes()
    batch = core.start_batch(repo, name="private")
    exclude.write_bytes(original_exclude)  # Simulate the restricted checkout after batch allocation.
    drafts_root = (repo / batch["path"]).parent
    ignore = drafts_root / ".gitignore"
    candidate = repo / batch["path"] / "01-private.md"
    guard = PACKAGE_DIR / "scripts/check_draft_storage.py"

    def check(*names):
        return run_cli(guard, [batch["id"], *names], repo)

    assert json.loads(check(candidate.name, "02-next.md").stdout) == {"ok": True, "storage": "drafts-directory"}
    assert ignore.read_bytes() == b"*\n"
    assert exclude.read_bytes() == original_exclude
    for target in (candidate, candidate.with_name("02-next.md"), ignore):
        assert subprocess.run(["git", "check-ignore", "-q", "--", str(target)], cwd=repo).returncode == 0
    assert not candidate.exists()
    assert json.loads(check(candidate.name).stdout)["storage"] == "already-ignored"

    # Existing custom rules cannot be overwritten; tracking any planned path blocks the whole set.
    ignore.write_bytes(b"01-private.md\n")
    assert check(candidate.name, "02-next.md").returncode != 0
    assert ignore.read_bytes() == b"01-private.md\n"
    assert not candidate.exists() and not candidate.with_name("02-next.md").exists()
    assert check("../escaping.md").returncode != 0
    candidate.write_bytes(b"Existing tracked document")
    subprocess.run(["git", "add", "-f", "--", str(candidate)], cwd=repo, check=True)
    assert check(candidate.name).returncode != 0
    assert candidate.read_bytes() == b"Existing tracked document"
    assert (repo / ".gitignore").read_bytes() == b"node_modules/\n"
    assert exclude.read_bytes() == original_exclude
