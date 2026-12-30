"""Portable issue-readers CLI, checkout/review behavior, 1.6.9 upgrade, and clean uninstall."""
from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

from harness_cli.cli import main as cli_main
from harness_cli.installer import CatalogueInstaller, Target
from harness_cli.manifest import SupportStatus, discover, load_tool
from harness_cli.pi_packages import package_root
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore


REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = REPO_ROOT / "harness/building/issue-readers"
SCRIPT = PACKAGE_DIR / "scripts/issue_context.py"
REPOSITORY = "example/project"


def load_module():
    spec = importlib.util.spec_from_file_location("issue_readers_context_cli", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout


def make_repo(tmp_path: Path, *, commits: int = 2, name: str = "checkout") -> Path:
    root = tmp_path / name
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "worker@example.invalid")
    git(root, "config", "user.name", "Worker")
    (root / "README.md").write_text("tracked\n", encoding="utf-8")
    (root / "old.py").write_text("old\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-m", "base")
    if commits > 1:
        (root / "README.md").write_text("edited\n", encoding="utf-8")
        (root / "new.py").write_text("new\n", encoding="utf-8")
        (root / "old.py").unlink()
        git(root, "add", "-A")
        git(root, "commit", "-m", "address the feature")
    return root


def env_without_gh() -> dict[str, str]:
    git_exe = shutil.which("git")
    assert git_exe is not None
    kept = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        directory = Path(entry)
        if any((directory / name).is_file() for name in ("gh", "gh.exe", "gh.cmd", "gh.bat")):
            continue
        kept.append(entry)
    git_dir = str(Path(git_exe).parent)
    if git_dir not in kept:
        kept.insert(0, git_dir)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ABOARD_", "HARNESS_", "CLAUDE_", "CODEX_", "PI_"))
    }
    env["PATH"] = os.pathsep.join(kept)
    assert shutil.which("gh", path=env["PATH"]) is None
    return env


def connection(nodes: list, cursor: str | None = None) -> dict:
    return {"nodes": nodes, "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}


def raw_issue(
    number: int,
    *,
    repo: str = REPOSITORY,
    body: str = "",
    state: str = "OPEN",
    labels: tuple[str, ...] = ("bug",),
    parent: tuple[str, int] | int | None = None,
    sub_issues: tuple[tuple[str, int] | int, ...] = (),
    blocked_by: tuple[tuple[str, int] | int, ...] = (),
    blocking: tuple[tuple[str, int] | int, ...] = (),
    comments: list[dict] | None = None,
    comments_cursor: str | None = None,
    mentioning_prs: list[dict] | None = None,
) -> dict:
    def ref_node(entry: tuple[str, int] | int) -> dict:
        item_repo, item_num = entry if isinstance(entry, tuple) else (repo, entry)
        return {
            "id": f"I_{item_repo}_{item_num}",
            "number": item_num,
            "title": f"Issue {item_num}",
            "state": "OPEN",
            "url": f"https://github.com/{item_repo}/issues/{item_num}",
            "repository": {"nameWithOwner": item_repo},
        }

    return {
        "id": f"I_{repo}_{number}",
        "number": number,
        "title": f"Issue {number}",
        "state": state,
        "url": f"https://github.com/{repo}/issues/{number}",
        "repository": {"nameWithOwner": repo},
        "body": body,
        "createdAt": "2026-01-02T00:00:00Z",
        "author": {"login": "author"},
        "parent": None if parent is None else ref_node(parent),
        "labels": connection([{"name": name} for name in labels]),
        "subIssues": connection([ref_node(item) for item in sub_issues]),
        "blockedBy": connection([ref_node(item) for item in blocked_by]),
        "blocking": connection([ref_node(item) for item in blocking]),
        "comments": connection(comments or [], comments_cursor),
        "timelineItems": connection([
            {"source": {"__typename": "PullRequest", **pr}}
            for pr in (mentioning_prs or [])
        ]),
    }


def fake_github(
    monkeypatch,
    module,
    issues: dict[tuple[str, int], dict],
    *,
    pages: dict[tuple[str, int, str], dict] | None = None,
    prs: dict[str, dict] | None = None,
    repo_failure: bool = False,
):
    real = subprocess.run
    requested: list[tuple[str, int]] = []

    def run(arguments, **kwargs):
        if arguments[0] != "gh":
            return real(arguments, **kwargs)
        if arguments[1] == "repo":
            if repo_failure:
                return subprocess.CompletedProcess(arguments, 1, "", "gh: not authenticated")
            return subprocess.CompletedProcess(arguments, 0, f"{REPOSITORY}\n", "")
        if arguments[1] == "pr":
            ref = arguments[3]
            found_pr = (prs or {}).get(ref)
            if found_pr is None:
                return subprocess.CompletedProcess(arguments, 1, "", f"gh: pull request {ref} not found")
            return subprocess.CompletedProcess(arguments, 0, json.dumps(found_pr), "")
        fields = dict(
            argument.split("=", 1) for argument in arguments
            if "=" in argument and not argument.startswith("query=")
        )
        key = (f"{fields['owner']}/{fields['repo']}", int(fields["number"]))
        if "cursor" in fields:
            page_payload = (pages or {}).get((*key, fields["cursor"]))
            return subprocess.CompletedProcess(
                arguments, 0, json.dumps({"data": {"repository": {"issue": page_payload}}}), ""
            )
        requested.append(key)
        found = issues.get(key)
        payload: dict = {"data": {"repository": {"issue": found}}}
        if found is None:
            payload["errors"] = [{
                "type": "NOT_FOUND",
                "path": ["repository", "issue"],
                "message": f"Could not resolve to an Issue with the number of {key[1]}.",
            }]
            return subprocess.CompletedProcess(
                arguments, 1, json.dumps(payload), f"gh: {payload['errors'][0]['message']}"
            )
        return subprocess.CompletedProcess(arguments, 0, json.dumps(payload), "")

    monkeypatch.setattr(module.subprocess, "run", run)
    return requested


# --- Reference recognition & Markdown link safety ---------------------------

@pytest.mark.parametrize("argument, expected", [
    ("42", [(REPOSITORY, 42)]),
    ("42, 51", [(REPOSITORY, 42), (REPOSITORY, 51)]),
    ("https://github.com/other/repo/issues/7", [("other/repo", 7)]),
    (
        "https://github.com/other/repo/issues/7, https://github.com/third/repo/issues/8",
        [("other/repo", 7), ("third/repo", 8)],
    ),
])
def test_strict_reference_mode_accepts_only_whole_reference_arguments(argument, expected):
    mod = load_module()
    assert mod.strict_references(argument, REPOSITORY) == expected


@pytest.mark.parametrize("argument", [
    "",
    "Fix the parser. See #123 for background.",
    "#42",
    "42 and 51",
    "0",
    "-1",
    "42, please",
    "https://github.com/other/repo/pull/7",
])
def test_arbitrary_text_never_enters_reference_mode(argument):
    mod = load_module()
    assert mod.strict_references(argument, REPOSITORY) is None


@pytest.mark.parametrize("body, expected", [
    ("Blocked by #9; also see (#10).", [9, 10]),
    ("See [security fix #3186](https://github.com/ChromeDevTools/chrome-devtools-mcp/pull/3186)", []),
    ("See [local PR #3186](https://github.com/example/project/pull/3186)", []),
    ("See [issue #3186](https://github.com/other/repo/issues/3186)", []),
    ("See [fix #3186](https://example.com/fix_(details) \"release #500\"); then #9", [9]),
    ("See [fix #3186][upstream]; then #9\n\n[upstream]: https://example.com/#500", [9]),
    ("See [#3186][]; then #9\n\n[#3186]: https://example.com/#500", [9]),
    ("See [#3186]; then #9\n\n[#3186]: https://example.com/#500", [9]),
    ("See https://example.com/#3186 and <https://example.com/#500>; then #9", [9]),
    ("See other/repo#3186, @other#500, and [#9].", [9]),
])
def test_body_relations_only_expand_unlinked_local_references(body, expected):
    mod = load_module()
    document = {
        "repository": REPOSITORY,
        "parent": None,
        "sub_issues": [],
        "blocked_by": [],
        "blocking": [],
        "body": body,
    }
    assert mod.relations(document) == [
        (REPOSITORY, number, "Referenced issue") for number in expected
    ]


# --- Offline / literal requests via real subprocess -------------------------

def test_literal_address_and_review_work_offline_without_gh_or_provider_env(tmp_path):
    repo = make_repo(tmp_path)
    env = env_without_gh()

    addr = subprocess.run(
        [sys.executable, str(SCRIPT), "address", "--target", "Fix parser. See #123.", "--format", "json"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert addr.returncode == 0, addr.stderr
    addr_data = json.loads(addr.stdout)
    assert addr_data["lookup_performed"] is False
    assert addr_data["issues"] == []
    assert addr_data["checkout"]["clean"] is True
    assert addr_data["checkout"]["starting_head"] == git(repo, "rev-parse", "HEAD").strip()

    rev = subprocess.run(
        [sys.executable, str(SCRIPT), "review", "--target", "focus on error paths", "--format", "json"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert rev.returncode == 0, rev.stderr
    rev_data = json.loads(rev.stdout)
    assert rev_data["lookup_performed"] is False
    assert rev_data["scope"]["kind"] == "commit"
    assert rev_data["scope"]["commit"] == git(repo, "rev-parse", "HEAD").strip()


# --- Paginated graph, cross-repo identity, depth, caps, dangling vs primary -

def test_paginated_graph_preserves_comments_blockers_prs_and_cross_repo_identity(tmp_path, monkeypatch, capsys):
    mod = load_module()
    root = make_repo(tmp_path)
    issues = {
        (REPOSITORY, 42): raw_issue(
            42,
            body="Body of 42. See #9 and [PR #3186](https://github.com/other/repo/pull/3186).",
            parent=("upstream/org", 7),
            sub_issues=[43],
            blocked_by=[("upstream/org", 11)],
            blocking=[55],
            comments=[{"author": {"login": "alice"}, "body": "first comment", "createdAt": "2026-01-02T01:00:00Z"}],
            comments_cursor="c-page-2",
            mentioning_prs=[{
                "id": "PR_1",
                "number": 88,
                "title": "Draft fix",
                "state": "OPEN",
                "isDraft": True,
                "url": "https://github.com/example/project/pull/88",
                "repository": {"nameWithOwner": REPOSITORY},
            }],
        ),
        ("upstream/org", 7): raw_issue(7, repo="upstream/org", body="Cross-repo parent."),
        (REPOSITORY, 43): raw_issue(43, body="Closed sub-issue.", state="CLOSED"),
        ("upstream/org", 11): raw_issue(11, repo="upstream/org", body="Cross-repo blocker."),
        (REPOSITORY, 55): raw_issue(55, body="Blocking issue."),
        (REPOSITORY, 9): raw_issue(9, body="Cycle back to #42."),
    }
    pages = {
        (REPOSITORY, 42, "c-page-2"): {
            "comments": connection([{"author": None, "body": "second page comment", "createdAt": "2026-01-02T02:00:00Z"}])
        }
    }
    requested = fake_github(monkeypatch, mod, issues, pages=pages)

    code = mod.main(["address", "42", "--cwd", str(root), "--depth", "1", "--format", "json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert requested == [
        (REPOSITORY, 42),
        ("upstream/org", 7),
        (REPOSITORY, 43),
        ("upstream/org", 11),
        (REPOSITORY, 55),
        (REPOSITORY, 9),
    ]
    primary = payload["issues"][0]
    assert [c["body"] for c in primary["comments"]] == ["first comment", "second page comment"]
    assert primary["mentioning_prs"][0]["number"] == 88
    assert [(doc["repository"], doc["number"]) for doc in payload["issues"]] == requested


def test_full_urls_resolve_from_their_repositories_even_when_local_repo_fails(tmp_path, monkeypatch, capsys):
    mod = load_module()
    root = make_repo(tmp_path)
    issues = {
        ("other/repo", 7): raw_issue(7, repo="other/repo", body="Elsewhere.", parent=("other/repo", 3)),
        ("other/repo", 3): raw_issue(3, repo="other/repo", body="Elsewhere parent."),
    }
    requested = fake_github(monkeypatch, mod, issues, repo_failure=True)
    assert mod.main(["address", "https://github.com/other/repo/issues/7", "--cwd", str(root), "--format", "json"]) == 0
    assert requested == [("other/repo", 7), ("other/repo", 3)]
    assert len(json.loads(capsys.readouterr().out)["issues"]) == 2


@pytest.mark.parametrize("depth, expected", [
    ("0", [(REPOSITORY, 1)]),
    ("1", [(REPOSITORY, 1), (REPOSITORY, 2)]),
    ("2", [(REPOSITORY, 1), (REPOSITORY, 2), (REPOSITORY, 3)]),
    (None, [(REPOSITORY, 1), (REPOSITORY, 2)]),
])
def test_relation_depth_is_configurable_and_defaults_to_one(depth, expected, tmp_path, monkeypatch):
    mod = load_module()
    root = make_repo(tmp_path)
    issues = {
        (REPOSITORY, 1): raw_issue(1, sub_issues=[2]),
        (REPOSITORY, 2): raw_issue(2, sub_issues=[3]),
        (REPOSITORY, 3): raw_issue(3, sub_issues=[4]),
        (REPOSITORY, 4): raw_issue(4),
    }
    requested = fake_github(monkeypatch, mod, issues)
    if depth is None:
        monkeypatch.delenv(mod.DEPTH_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(mod.DEPTH_VARIABLE, depth)
    assert mod.main(["address", "1", "--cwd", str(root)]) == 0
    assert requested == expected


def test_invalid_depth_and_caps_are_explicitly_reported(tmp_path, monkeypatch, capsys):
    mod = load_module()
    root = make_repo(tmp_path)
    monkeypatch.setenv(mod.DEPTH_VARIABLE, "deep")
    assert mod.main(["address", "1", "--cwd", str(root)]) == 2
    assert mod.DEPTH_VARIABLE in capsys.readouterr().err

    monkeypatch.setenv(mod.DEPTH_VARIABLE, "1")
    children = list(range(2, 12))
    issues = {(REPOSITORY, 1): raw_issue(1, sub_issues=children)}
    for number in children:
        issues[(REPOSITORY, number)] = raw_issue(number, body="x" * 400)
    requested = fake_github(monkeypatch, mod, issues)
    assert mod.main(["address", "1", "--cwd", str(root), "--max-related", "3", "--max-chars", "500"]) == 0
    out = capsys.readouterr().out
    assert len(requested) == 4
    assert "## Omitted context" in out
    assert "3-issue limit" in out
    assert "Omitted for context size" in out


@pytest.mark.parametrize("mode", ["address", "review"])
def test_dangling_related_references_skip_while_missing_primary_and_auth_failures_exit_2(
    mode, tmp_path, monkeypatch, capsys,
):
    mod = load_module()
    root = make_repo(tmp_path)
    issues = {
        (REPOSITORY, 1): raw_issue(1, body="See #99, then #2.", sub_issues=[98]),
        (REPOSITORY, 2): raw_issue(2, body="Valid related."),
    }
    requested = fake_github(monkeypatch, mod, issues)
    assert mod.main([mode, "1", "--cwd", str(root), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [doc["number"] for doc in data["issues"]] == [1, 2]
    assert requested == [(REPOSITORY, 1), (REPOSITORY, 98), (REPOSITORY, 99), (REPOSITORY, 2)]

    assert mod.main([mode, "99", "--cwd", str(root)]) == 2
    assert "could not find issue example/project#99" in capsys.readouterr().err

    fake_github(monkeypatch, mod, issues, repo_failure=True)
    assert mod.main([mode, "1", "--cwd", str(root)]) == 2
    assert "could not resolve the current GitHub repository" in capsys.readouterr().err


# --- Interactive dirty/closed vs strict automated admission -----------------

@pytest.mark.parametrize("dirty", ["staged", "unstaged", "untracked"])
def test_dirty_worktree_reports_facts_interactively_and_rejects_in_strict_mode(
    dirty, tmp_path, monkeypatch, capsys,
):
    mod = load_module()
    root = make_repo(tmp_path)
    fake_github(monkeypatch, mod, {(REPOSITORY, 42): raw_issue(42)})
    if dirty == "untracked":
        (root / "unrelated-notes.txt").write_text("draft\n", encoding="utf-8")
        expected_file = "unrelated-notes.txt"
    else:
        (root / "README.md").write_text("overlapping edit\n", encoding="utf-8")
        if dirty == "staged":
            git(root, "add", "-A")
        expected_file = "README.md"

    # Interactive mode succeeds and reports exact dirty files so agent can inspect unrelated vs overlapping work.
    assert mod.main(["address", "42", "--cwd", str(root), "--format", "json"]) == 0
    interactive = json.loads(capsys.readouterr().out)
    assert interactive["checkout"]["clean"] is False
    assert any(expected_file in entry for entry in interactive["checkout"]["changed_files"])

    # Strict mode rejects dirty worktree with actionable error.
    assert mod.main(["address", "42", "--cwd", str(root), "--strict"]) == 2
    assert "completely clean Git worktree" in capsys.readouterr().err

    # Authorized continuation bypasses strict clean-worktree rejection.
    assert mod.main(["address", "42", "--cwd", str(root), "--strict", "--continuation", "--format", "json"]) == 0
    continued = json.loads(capsys.readouterr().out)
    assert continued["continuation"] is True

    # Aboard env continuation also works without CLI flag.
    monkeypatch.setenv("ABOARD_AGENT_TYPE", "address")
    monkeypatch.setenv("ABOARD_WORKER_CONTINUATION", "1")
    assert mod.main(["address", "42", "--cwd", str(root), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["continuation"] is True


def test_ignored_files_do_not_count_as_dirty_even_in_strict_mode(tmp_path, monkeypatch, capsys):
    mod = load_module()
    root = make_repo(tmp_path)
    (root / ".gitignore").write_text("build/\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-m", "ignore")
    (root / "build").mkdir()
    (root / "build" / "artifact.js").write_text("x\n", encoding="utf-8")
    fake_github(monkeypatch, mod, {(REPOSITORY, 42): raw_issue(42)})

    assert mod.main(["address", "42", "--cwd", str(root), "--strict", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["checkout"]["clean"] is True
    assert mod.main(["review", "--cwd", str(root), "--strict", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["checkout"]["clean"] is True


def test_closed_primary_issue_is_reported_interactively_and_rejected_strictly(
    tmp_path, monkeypatch, capsys,
):
    mod = load_module()
    root = make_repo(tmp_path)
    issues = {
        (REPOSITORY, 42): raw_issue(
            42,
            state="CLOSED",
            body="Already fixed?",
            comments=[{"author": {"login": "maintainer"}, "body": "Shipped in PR #99."}],
        ),
        (REPOSITORY, 43): raw_issue(43, state="OPEN", parent=42),
    }
    fake_github(monkeypatch, mod, issues)

    # Interactive mode includes full closed issue history and flags closed_primary_issues.
    assert mod.main(["address", "42", "--cwd", str(root), "--format", "json"]) == 0
    interactive = json.loads(capsys.readouterr().out)
    assert interactive["closed_primary_issues"] == [f"{REPOSITORY}#42"]
    assert interactive["issues"][0]["comments"][0]["body"] == "Shipped in PR #99."

    # Strict mode rejects closed primary issue, but still allows closed related issues.
    assert mod.main(["address", "42", "--cwd", str(root), "--strict"]) == 2
    assert "only addresses open issues" in capsys.readouterr().err

    assert mod.main(["address", "43", "--cwd", str(root), "--strict", "--format", "json"]) == 0
    assert [doc["number"] for doc in json.loads(capsys.readouterr().out)["issues"]] == [43, 42]

    # Review always accepts closed requirement issues.
    assert mod.main(["review", "42", "--cwd", str(root), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["issues"][0]["state"] == "CLOSED"


# --- Review target pinning: root commit, renames, ranges, PR, diff file -----

def test_review_pins_head_renames_and_root_commits(tmp_path, capsys):
    mod = load_module()
    root_only = make_repo(tmp_path, commits=1, name="root-only")
    assert mod.main(["review", "--cwd", str(root_only), "--format", "json"]) == 0
    root_data = json.loads(capsys.readouterr().out)
    assert root_data["scope"]["kind"] == "commit"
    assert root_data["scope"]["is_root_commit"] is True
    assert root_data["scope"]["parent_commit"] is None
    assert sorted(root_data["scope"]["files"]) == ["added: README.md", "added: old.py"]

    repo = make_repo(tmp_path, commits=2, name="renamed")
    git(repo, "mv", "new.py", "renamed.py")
    git(repo, "commit", "-m", "rename")
    assert mod.main(["review", "--cwd", str(repo), "--format", "json"]) == 0
    renamed_data = json.loads(capsys.readouterr().out)
    assert renamed_data["scope"]["files"] == ["renamed: new.py -> renamed.py"]
    assert renamed_data["scope"]["parent_commit"] == git(repo, "rev-parse", "HEAD^").strip()


def test_review_pins_working_tree_without_exposing_last_commit_subject(tmp_path, capsys):
    mod = load_module()
    repo = make_repo(tmp_path)
    (repo / "README.md").write_text("uncommitted\n", encoding="utf-8")
    (repo / "scratch.txt").write_text("new\n", encoding="utf-8")

    assert mod.main(["review", "--cwd", str(repo)]) == 0
    markdown = capsys.readouterr().out
    assert "working-tree review target" in markdown
    assert "README.md" in markdown
    assert "scratch.txt" in markdown
    assert "address the feature" not in markdown


def test_review_honors_explicit_range_merge_base_pr_diff_file_and_caller_pinned_scope(
    tmp_path, monkeypatch, capsys,
):
    mod = load_module()
    repo = make_repo(tmp_path)
    first = git(repo, "rev-parse", "HEAD^").strip()
    second = git(repo, "rev-parse", "HEAD").strip()

    # Explicit double-dot range
    assert mod.main(["review", f"{first}..{second}", "--cwd", str(repo), "--format", "json"]) == 0
    range_data = json.loads(capsys.readouterr().out)
    assert range_data["scope"]["kind"] == "range"
    assert range_data["scope"]["range"] == f"{first}..{second}"
    assert "added: new.py" in range_data["scope"]["files"]

    # Explicit triple-dot merge-base range
    git(repo, "checkout", "-b", "topic")
    (repo / "topic.txt").write_text("topic\n", encoding="utf-8")
    git(repo, "add", "topic.txt")
    git(repo, "commit", "-m", "topic commit")
    assert mod.main(["review", "--rev", "main...topic", "--cwd", str(repo), "--format", "json"]) == 0
    mb_data = json.loads(capsys.readouterr().out)
    assert mb_data["scope"]["kind"] == "range"
    assert mb_data["scope"]["files"] == ["added: topic.txt"]

    # Explicit diff file
    patch = tmp_path / "change.diff"
    patch.write_text("diff --git a/foo.py b/foo.py\n--- a/foo.py\n+++ b/foo.py\n@@ -1 +1 @@\n-a\n+b\n", encoding="utf-8")
    assert mod.main(["review", "--diff-file", str(patch), "--cwd", str(repo), "--format", "json"]) == 0
    diff_data = json.loads(capsys.readouterr().out)
    assert diff_data["scope"]["kind"] == "diff_file"
    assert diff_data["scope"]["files"] == ["diff: foo.py"]

    # Explicit PR URL
    pr_url = "https://github.com/example/project/pull/77"
    fake_github(
        monkeypatch,
        mod,
        {},
        prs={
            pr_url: {
                "number": 77,
                "title": "Add PR review support",
                "url": pr_url,
                "state": "OPEN",
                "baseRefName": "main",
                "headRefName": "topic",
                "baseRefOid": first,
                "headRefOid": second,
                "files": [{"path": "topic.txt"}],
            }
        },
    )
    assert mod.main(["review", pr_url, "--cwd", str(repo), "--format", "json"]) == 0
    pr_data = json.loads(capsys.readouterr().out)
    assert pr_data["scope"]["kind"] == "pull_request"
    assert pr_data["scope"]["pr_number"] == 77
    assert pr_data["scope"]["files"] == ["changed: topic.txt"]

    # Caller-supplied pinned range allows uncommitted HITL handoff and rejects invalid ranges.
    git(repo, "checkout", "main")
    git(repo, "reset", "--mixed", first)
    monkeypatch.setenv("ABOARD_REVIEW_RANGE", f"{first}..{second}")
    assert mod.main(["review", "--cwd", str(repo), "--strict", "--format", "json"]) == 0
    pinned = json.loads(capsys.readouterr().out)
    assert pinned["scope"]["kind"] == "pinned_range"
    assert pinned["scope"]["range"] == f"{first}..{second}"

    monkeypatch.setenv("ABOARD_REVIEW_RANGE", "not-a-sha..range")
    assert mod.main(["review", "--cwd", str(repo)]) == 2
    assert "invalid pinned review range" in capsys.readouterr().err


def test_review_strict_rejects_dirty_worktree_unless_continuation_or_pinned_range(tmp_path, capsys):
    mod = load_module()
    repo = make_repo(tmp_path)
    (repo / "README.md").write_text("review fix\n", encoding="utf-8")

    assert mod.main(["review", "--cwd", str(repo), "--strict"]) == 2
    assert "completely clean Git worktree" in capsys.readouterr().err

    assert mod.main(["review", "--cwd", str(repo), "--strict", "--continuation", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["continuation"] is True


def test_missing_git_repository_exits_2(tmp_path, capsys):
    mod = load_module()
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / ".git").write_text("not a gitdir", encoding="utf-8")
    assert mod.main(["review", "--cwd", str(plain)]) == 2
    assert "requires a Git repository" in capsys.readouterr().err
    assert mod.main(["address", "--cwd", str(plain)]) == 2
    assert "requires a Git repository" in capsys.readouterr().err


# --- Skill metadata, independent resolution, 1.6.9 upgrade, uninstall -------

@pytest.mark.parametrize("skill", ["address-this", "review-this"])
def test_skills_are_manual_only_and_resolve_script_independently(skill, tmp_path):
    skill_md = PACKAGE_DIR / skill / "SKILL.md"
    _, frontmatter, body = skill_md.read_text(encoding="utf-8").split("---", 2)
    meta = yaml.safe_load(frontmatter)
    assert meta["name"] == skill
    assert meta["disable-model-invocation"] is True
    assert body.strip()

    openai = yaml.safe_load((PACKAGE_DIR / skill / "chatgpt/openai.yaml").read_text(encoding="utf-8"))
    assert openai["policy"]["allow_implicit_invocation"] is False

    # Copy ONLY this single skill into an isolated directory and execute its bundled script.
    isolated = tmp_path / "solo" / skill
    (isolated / "scripts").mkdir(parents=True)
    shutil.copy2(skill_md, isolated / "SKILL.md")
    shutil.copy2(SCRIPT, isolated / "scripts/issue_context.py")

    repo = make_repo(tmp_path)
    subcommand = "address" if skill == "address-this" else "review"
    run = subprocess.run(
        [sys.executable, str(isolated / "scripts/issue_context.py"), subcommand, "--format", "json"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env_without_gh(),
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["mode"] == subcommand


def _stage_previous_1_6_9(tmp_path: Path):
    """Build a synthetic 1.6.9 issue-readers package matching the pre-#38 layout."""
    prev = tmp_path / "prev-issue-readers-1.6.9"
    for subdir in (
        "address-this/chatgpt",
        "review-this/chatgpt",
        "claude",
        "chatgpt",
        "pi",
    ):
        (prev / subdir).mkdir(parents=True)
    (prev / "harness.toml").write_text(
        'name = "issue-readers"\n'
        'version = "1.6.9"\n'
        'description = "Prepare issue and commit context for address and review workers"\n'
        'requires = ["git", "gh"]\n'
        'dependencies = [{ name = "pi-issue-workflows", version = ">=1.0.3,<2.0.0", lifecycle = "coupled", platforms = ["pi"] }]\n\n'
        '[platforms.pi]\nstatus = "supported"\n\n'
        '[platforms.claude]\nstatus = "supported"\nfragment = "claude/settings.fragment.json"\n\n'
        '[platforms.chatgpt]\nstatus = "supported"\nfragment = "chatgpt/hooks.fragment.json"\n\n'
        '[[files]]\nsrc = "address-this/SKILL.md"\ndest = "address-this/SKILL.md"\nroot = "skills"\nstarter = true\n\n'
        '[[files]]\nsrc = "review-this/SKILL.md"\ndest = "review-this/SKILL.md"\nroot = "skills"\nstarter = true\n\n'
        '[[files]]\nsrc = "issue_readers_hook.py"\ndest = "issue_readers_hook.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "issue_readers_hook.py"\ndest = "issue_readers_hook.py"\nroot = "support"\nplatforms = ["pi"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "issue_graph.py"\ndest = "issue_graph.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\n\n'
        '[[files]]\nsrc = "issue_graph.py"\ndest = "issue_graph.py"\nroot = "support"\nplatforms = ["pi"]\n\n'
        '[[files]]\nsrc = "address-this/chatgpt/openai.yaml"\ndest = "address-this/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n\n'
        '[[files]]\nsrc = "review-this/chatgpt/openai.yaml"\ndest = "review-this/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n\n'
        '[[files]]\nsrc = "pi/extension.ts"\ndest = ".harness-issue-readers/index.ts"\nroot = "extensions"\nplatforms = ["pi"]\n\n'
        '[[files]]\nsrc = "issue_readers_pi.py"\ndest = "issue_readers_pi.py"\nroot = "support"\nplatforms = ["pi"]\n',
        encoding="utf-8",
    )
    for skill in ("address-this", "review-this"):
        (prev / skill / "SKILL.md").write_text(
            f"---\nname: {skill}\ndescription: Legacy 1.6.9.\ndisable-model-invocation: true\n---\nLegacy hook body.\n",
            encoding="utf-8",
        )
        (prev / skill / "chatgpt/openai.yaml").write_text(
            "policy:\n  allow_implicit_invocation: false\n", encoding="utf-8"
        )
    (prev / "issue_readers_hook.py").write_text("# legacy 1.6.9 hook\n", encoding="utf-8")
    (prev / "issue_graph.py").write_text("# legacy 1.6.9 graph\n", encoding="utf-8")
    (prev / "issue_readers_pi.py").write_text("# legacy 1.6.9 pi helper\n", encoding="utf-8")
    (prev / "pi/extension.ts").write_text("export default function () {}\n", encoding="utf-8")
    (prev / "claude/settings.fragment.json").write_text(
        json.dumps({
            "hooks": {
                "UserPromptSubmit": [{
                    "hooks": [{
                        "type": "command",
                        "command": "${PYTHON}",
                        "args": ["${CLAUDE_DIR}/hooks/issue_readers_hook.py", "--claude"],
                        "timeout": 120,
                    }]
                }]
            }
        }),
        encoding="utf-8",
    )
    (prev / "chatgpt/hooks.fragment.json").write_text(
        json.dumps({
            "hooks": {
                "UserPromptSubmit": [{
                    "hooks": [{
                        "type": "command",
                        "command": '${PYTHON} "${HOOKS_DIR}/issue_readers_hook.py" --chatgpt',
                        "timeout": 120,
                    }]
                }]
            }
        }),
        encoding="utf-8",
    )
    return load_tool(prev)


def _seed_unrelated(project: Path, home: Path, pi_agent: Path, platform: Platform, scope: str):
    if platform is Platform.CLAUDE:
        base = (project / ".claude") if scope == "project" else (home / ".claude")
        skill = base / "skills/personal/SKILL.md"
        settings = base / "settings.json"
        settings_obj = {"env": {"KEEP_ME": "1"}}
    elif platform is Platform.CHATGPT:
        skill_base = (project / ".agents") if scope == "project" else (home / ".agents")
        cfg_base = (project / ".codex") if scope == "project" else (home / ".codex")
        skill = skill_base / "skills/personal/SKILL.md"
        settings = cfg_base / "hooks.json"
        settings_obj = {
            "hooks": {
                "PreToolUse": [{
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "/user/personal-codex-hook.sh"}],
                }]
            }
        }
    else:
        base = (project / ".pi") if scope == "project" else pi_agent
        skill = base / "skills/personal/SKILL.md"
        settings = base / "settings.json"
        settings_obj = {"theme": "personal", "packages": ["./personal-pkg"]}

    skill.parent.mkdir(parents=True, exist_ok=True)
    skill_body = "---\nname: personal\ndescription: Personal skill.\n---\n"
    skill.write_text(skill_body, encoding="utf-8")
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(settings_obj), encoding="utf-8")
    return skill, skill_body, settings, settings_obj


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI])
@pytest.mark.parametrize("scope", ["project", "user"])
def test_issue_readers_upgrades_from_1_6_9_and_uninstalls_cleanly(
    tmp_path, monkeypatch, capsys, platform, scope,
):
    project = make_repo(tmp_path, name="project")
    home = tmp_path / "home"
    home.mkdir()
    pi_agent = tmp_path / "pi-agent"
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_agent))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: home))

    personal_skill, personal_body, settings_path, expected_settings = _seed_unrelated(
        project, home, pi_agent, platform, scope
    )

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["issue-readers"] = replace(_stage_previous_1_6_9(tmp_path), requires=())
    previous_catalogue["pi-issue-workflows"] = replace(
        load_tool(REPO_ROOT / "harness/archived/pi-issue-workflows"), requires=()
    )
    common = [
        *(["--root", str(project)] if scope == "project" else []),
        "--platform", platform.value,
        "--scope", scope,
        "--json",
    ]

    # 1. Install previous 1.6.9 hook/extension version.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    target = Target.for_user(platform) if scope == "user" else Target.for_project(project, platform)
    if platform in (Platform.CLAUDE, Platform.CHATGPT):
        assert target.destination_path("hooks", "issue_readers_hook.py").is_file()
        assert target.destination_path("hooks", "issue_graph.py").is_file()
        assert "issue_readers_hook.py" in settings_path.read_text(encoding="utf-8")
    else:
        assert (package_root(target.install_root, "issue-readers") / "extensions/.harness-issue-readers/index.ts").is_file()
        assert (package_root(target.install_root, "pi-issue-workflows") / "harness/pi-issue-workflows/workflows.ts").is_file()

    # 2. Upgrade unmodified installation from 1.6.9 to 1.7.0.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    upgrade_out = capsys.readouterr()
    upgrade_result = json.loads(upgrade_out.out)
    assert upgrade_result["ok"] is True
    assert "preservedStarters" not in upgrade_result["results"][0]
    changes = upgrade_result["results"][0]["changes"]
    assert {"action": "upgrade", "package": "issue-readers", "reason": "1.6.9 -> 1.7.0"} in changes
    if platform is Platform.PI:
        assert any(c["action"] == "remove" and c["package"] == "pi-issue-workflows" for c in changes)

    for skill in ("address-this", "review-this"):
        installed_skill = target.destination_path("skills", f"{skill}/SKILL.md")
        installed_script = target.destination_path("skills", f"{skill}/scripts/issue_context.py")
        assert installed_skill.read_bytes() == (PACKAGE_DIR / skill / "SKILL.md").read_bytes()
        assert installed_script.read_bytes() == SCRIPT.read_bytes()
        assert not installed_skill.with_name("SKILL.harness-new.md").exists()
        assert (
            target.destination_path("skills", f"{skill}/agents/openai.yaml").exists()
            is (platform is Platform.CHATGPT)
        )

    if platform in (Platform.CLAUDE, Platform.CHATGPT):
        assert not target.destination_path("hooks", "issue_readers_hook.py").exists()
        assert not target.destination_path("hooks", "issue_graph.py").exists()
        assert "issue_readers_hook.py" not in settings_path.read_text(encoding="utf-8")
    else:
        assert not package_root(target.install_root, "issue-readers").exists()
        assert not package_root(target.install_root, "pi-issue-workflows").exists()
        assert not package_root(target.install_root, "pi-transport").exists()

    assert personal_skill.read_text(encoding="utf-8") == personal_body
    assert json.loads(settings_path.read_text(encoding="utf-8")) == expected_settings

    # 3. Clean uninstall removes both skills and scripts while preserving unrelated state.
    assert cli_main(["uninstall", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    for skill in ("address-this", "review-this"):
        assert not target.destination_path("skills", f"{skill}/SKILL.md").exists()
        assert not target.destination_path("skills", f"{skill}/scripts/issue_context.py").exists()
    assert personal_skill.read_text(encoding="utf-8") == personal_body
    assert json.loads(settings_path.read_text(encoding="utf-8")) == expected_settings


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT])
def test_upgrade_from_1_6_9_preserves_user_edited_starters_and_writes_safe_update_copy(
    tmp_path, monkeypatch, capsys, platform,
):
    project = make_repo(tmp_path, name="project")
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["issue-readers"] = replace(_stage_previous_1_6_9(tmp_path), requires=())
    previous_catalogue["pi-issue-workflows"] = replace(
        load_tool(REPO_ROOT / "harness/archived/pi-issue-workflows"), requires=()
    )
    common = ["--root", str(project), "--platform", platform.value, "--scope", "project", "--json"]

    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    target = Target.for_project(project, platform)
    edited_address = target.destination_path("skills", "address-this/SKILL.md")
    custom_body = "---\nname: address-this\ndescription: Custom.\ndisable-model-invocation: true\n---\nTeam custom instructions.\n"
    edited_address.write_text(custom_body, encoding="utf-8")

    # Upgrade from 1.6.9 -> 1.7.0:
    # - Edited address-this/SKILL.md is preserved byte-for-byte with SKILL.harness-new.md beside it.
    # - Unedited review-this/SKILL.md is upgraded directly with no .harness-new file.
    # - Old hooks & settings fragments are removed cleanly.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["ok"] is True

    preserved = result["results"][0]["preservedStarters"]
    assert len(preserved) == 1
    assert Path(preserved[0]["path"]).resolve() == edited_address.resolve()
    update_copy = Path(preserved[0]["updatedDefault"])
    assert update_copy.name == "SKILL.harness-new.md"
    assert update_copy.read_bytes() == (PACKAGE_DIR / "address-this/SKILL.md").read_bytes()
    assert "warning: preserved customized starter" in captured.err
    assert edited_address.read_text(encoding="utf-8") == custom_body

    review_skill = target.destination_path("skills", "review-this/SKILL.md")
    assert review_skill.read_bytes() == (PACKAGE_DIR / "review-this/SKILL.md").read_bytes()
    assert not review_skill.with_name("SKILL.harness-new.md").exists()
    assert not target.destination_path("hooks", "issue_readers_hook.py").exists()

    # Manually removing SKILL.harness-new.md after merging leaves a clean up-to-date install.
    update_copy.unlink()
    assert cli_main(["upgrade", *common]) == 0
    noop = json.loads(capsys.readouterr().out)
    assert noop["results"][0]["status"] == "unchanged"
    assert not update_copy.exists()

    # Re-creating via fresh upgrade test: verify uninstall removes owned files & keeps user-edited starter.
    assert cli_main(["uninstall", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert edited_address.read_text(encoding="utf-8") == custom_body
    assert not review_skill.exists()
    assert not target.destination_path("skills", "address-this/scripts/issue_context.py").exists()
    assert not target.destination_path("skills", "review-this/scripts/issue_context.py").exists()


def test_pi_upgrade_from_1_6_9_preserves_coinstalled_issue_writers(
    tmp_path, monkeypatch, capsys,
):
    project = make_repo(tmp_path, name="project")
    pi_agent = tmp_path / "pi-agent"
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_agent))

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["issue-readers"] = replace(_stage_previous_1_6_9(tmp_path), requires=())
    previous_catalogue["pi-issue-workflows"] = replace(
        load_tool(REPO_ROOT / "harness/archived/pi-issue-workflows"), requires=()
    )
    # Include archived pi-issue-workflows so the simulated 1.6.9 issue-readers install resolves its old dependency.
    archived_workflows = replace(load_tool(REPO_ROOT / "harness/archived/pi-issue-workflows"), requires=())
    previous_catalogue["pi-issue-workflows"] = archived_workflows
    common = ["--root", str(project), "--platform", "pi", "--scope", "project", "--json"]

    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "issue-readers", "issue-writers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    platform_root = project / ".pi"
    assert (package_root(platform_root, "issue-readers") / "extensions/.harness-issue-readers/index.ts").is_file()
    assert (package_root(platform_root, "pi-issue-workflows") / "harness/pi-issue-workflows/workflows.ts").is_file()
    for skill_name in ("to-spec", "draft-issues", "publish-issues"):
        assert (platform_root / "skills" / skill_name / "SKILL.md").is_file()

    # Upgrade to 1.7.0: issue-readers becomes standalone skills; archived pi-issue-workflows is removed; issue-writers survives.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not package_root(platform_root, "issue-readers").exists()
    assert not package_root(platform_root, "pi-issue-workflows").exists()
    assert (platform_root / "skills/address-this/SKILL.md").is_file()
    assert (platform_root / "skills/address-this/scripts/issue_context.py").is_file()
    assert (platform_root / "skills/review-this/SKILL.md").is_file()
    assert (platform_root / "skills/review-this/scripts/issue_context.py").is_file()
    for skill_name in ("to-spec", "draft-issues", "publish-issues"):
        assert (platform_root / "skills" / skill_name / "SKILL.md").is_file()

    # Uninstall issue-readers: standalone issue-writers still survives.
    assert cli_main(["uninstall", "issue-readers", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not (platform_root / "skills/address-this").exists()
    assert not (platform_root / "skills/review-this").exists()
    for skill_name in ("to-spec", "draft-issues", "publish-issues"):
        assert (platform_root / "skills" / skill_name / "SKILL.md").is_file()
