"""Complete paginated issue context and Pi issue-writer session isolation."""
import json
from pathlib import Path
import sys
import subprocess
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness/building/issue-readers/scripts"))
sys.path.insert(0, str(ROOT / "harness/building/issue-writers"))
import issue_context as readers
import issue_writers_pi as writers


def issue(number, **values):
    return {
        "number": number,
        "repository": "acme/demo",
        "title": f"Issue {number}",
        "state": "OPEN",
        "body": "",
        "labels": [],
        "parent": None,
        "sub_issues": [],
        "blocked_by": [],
        "blocking": [],
        "comments": [],
        "mentioning_prs": [],
        **values,
    }


def init_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    for args in (
        ["init", "-b", "main"],
        ["config", "user.email", "worker@example.invalid"],
        ["config", "user.name", "Worker"],
    ):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    (root / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)
    return root


def test_portable_reader_collects_paginated_graph_and_follows_relations_once(monkeypatch, tmp_path):
    root = init_repo(tmp_path)
    monkeypatch.setattr(readers, "current_repository", lambda *args: "acme/demo")
    monkeypatch.setenv("HARNESS_ISSUE_CONTEXT_DEPTH", "1")
    calls = []

    def get(repo, number, cwd, skill="issue-context"):
        calls.append((repo, number))
        return issue(
            number,
            parent={"number": 2, "repository": {"nameWithOwner": repo}},
            blocked_by=[{"number": 2, "repository": {"nameWithOwner": repo}}],
            comments=[{"body": str(i), "author": {"login": "alice"}} for i in range(150)],
        )

    monkeypatch.setattr(readers, "get_issue", get)
    result = readers.prepare_address("1", root)
    assert len(result["issues"][0]["comments"]) == 150
    assert calls == [("acme/demo", 1), ("acme/demo", 2)]


@pytest.mark.parametrize("mode", ["address", "review"])
def test_portable_reader_link_label_never_fetches_unrelated_local_issue(monkeypatch, tmp_path, mode):
    root = init_repo(tmp_path)
    monkeypatch.setenv("HARNESS_ISSUE_CONTEXT_DEPTH", "1")
    body = "See [security fix #3186](https://github.com/ChromeDevTools/chrome-devtools-mcp/pull/3186). Related to #9."
    calls = []

    def get(repo, number, cwd, skill="issue-context"):
        calls.append((repo, number))
        assert number in {491, 9}
        return issue(number, body=body if number == 491 else "")

    monkeypatch.setattr(readers, "get_issue", get)
    url = "https://github.com/acme/demo/issues/491"
    if mode == "address":
        readers.prepare_address(url, root)
    else:
        readers.prepare_review(url, root)
    assert calls == [("acme/demo", 491), ("acme/demo", 9)]


@pytest.mark.parametrize("mode", ["address", "review"])
@pytest.mark.parametrize("primary", [491, 99])
def test_portable_reader_skips_missing_related_but_blocks_missing_primary(monkeypatch, tmp_path, mode, primary):
    root = init_repo(tmp_path)
    monkeypatch.setenv("HARNESS_ISSUE_CONTEXT_DEPTH", "1")
    real_run = subprocess.run
    calls = []

    def run(command, **kwargs):
        if command[0] != "gh":
            return real_run(command, **kwargs)
        number = int(next(value.split("=", 1)[1] for value in command if value.startswith("number=")))
        calls.append(number)
        if number == 99:
            payload = {"data": {"repository": {"issue": None}}, "errors": [
                {"type": "NOT_FOUND", "path": ["repository", "issue"], "message": "Missing issue"},
            ]}
            return subprocess.CompletedProcess(command, 1, json.dumps(payload), "gh: Missing issue")
        document = {
            "number": number,
            "title": f"Issue {number}",
            "state": "OPEN",
            "body": "See #99, then #9, and #99 again." if number == 491 else "",
            "author": {"login": "alice"},
            "parent": None,
            "labels": {"nodes": []},
            "subIssues": {"nodes": []},
            "blockedBy": {"nodes": []},
            "blocking": {"nodes": []},
            "comments": {"nodes": []},
            "timelineItems": {"nodes": []},
        }
        return subprocess.CompletedProcess(command, 0, json.dumps({"data": {"repository": {"issue": document}}}), "")

    monkeypatch.setattr(readers.subprocess, "run", run)
    url = f"https://github.com/acme/demo/issues/{primary}"
    fn = readers.prepare_address if mode == "address" else readers.prepare_review
    if primary == 99:
        with pytest.raises(readers.Blocked):
            fn(url, root)
        assert calls == [99]
    else:
        result = fn(url, root)
        assert [doc["number"] for doc in result["issues"]] == [491, 9]
        assert calls == [491, 99, 9]


def test_closed_issue_is_reported_interactively_and_blocked_in_strict_mode(monkeypatch, tmp_path):
    root = init_repo(tmp_path)
    monkeypatch.setattr(readers, "get_issue", lambda *args: issue(1, state="CLOSED"))
    interactive = readers.prepare_address("https://github.com/acme/demo/issues/1", root)
    assert interactive["closed_primary_issues"] == ["acme/demo#1"]
    assert interactive["issues"][0]["state"] == "CLOSED"

    with pytest.raises(readers.Blocked):
        readers.prepare_address("https://github.com/acme/demo/issues/1", root, strict=True)


def test_literal_address_has_no_github_lookup(monkeypatch, tmp_path):
    root = init_repo(tmp_path)
    monkeypatch.setattr(readers, "get_issue", lambda *args: pytest.fail("Literal text fetched GitHub"))
    result = readers.prepare_address("fix the bug mentioned in #1", root)
    assert result["lookup_performed"] is False
    assert result["issues"] == []


def test_pi_identity_is_namespaced_and_reproducible():
    native = str(uuid.uuid4())
    session = writers.issues_session_id(native)
    assert uuid.UUID(session).version == 5
    assert session == writers.issues_session_id(native)
    assert session != native
    assert session != str(uuid.uuid5(uuid.NAMESPACE_URL, f"harness:issues:chatgpt:{native}"))
    assert session != writers.issues_session_id(str(uuid.uuid4()))
    with pytest.raises(ValueError):
        writers.issues_session_id("")


@pytest.mark.parametrize("skill", ["draft-issue", "draft-issues", "to-spec-draft-issue"])
def test_all_drafting_skills_prepare_native_session_store(monkeypatch, tmp_path, skill):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    session = writers.issues_session_id("native-id")
    request = {"version": 1, "cwd": str(tmp_path), "sessionId": "native-id", "operation": "prepare", "skill": skill}
    assert writers.evaluate(request)["ok"]
    drafts = tmp_path / writers.core.DRAFTS_DIR
    assert (drafts / ".gitignore").read_text() == "*\n"
    (drafts / writers.core.draft_name(session, 0)).write_text("# Draft\n")
    next_path = writers.core.next_draft_path(tmp_path, session)
    assert next_path.name == writers.core.draft_name(session, 1)


def test_response_only_spec_leaves_draft_store_untouched(monkeypatch, tmp_path):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    request = {"version": 1, "cwd": str(tmp_path), "sessionId": "native-id",
               "operation": "prepare", "skill": "to-spec"}
    assert writers.evaluate(request)["ok"]
    assert not (tmp_path / writers.core.DRAFTS_DIR).exists()


def test_notice_consumed_by_same_pi_session_only(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    session = writers.issues_session_id("one")
    writers.core.queue_notice(tmp_path, session, [], 1)
    request = {"version": 1, "cwd": str(tmp_path), "operation": "notice", "sessionId": "two"}
    assert not writers.evaluate(request)["message"]
    request["sessionId"] = "one"
    assert writers.evaluate(request)["message"]
    assert not writers.evaluate(request)["message"]


def test_publish_unknown_arguments_never_mutates(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(writers.core, "publish_issues", lambda *args: pytest.fail("Invalid command published"))
    assert writers.evaluate({"version": 1, "cwd": str(tmp_path), "sessionId": "native", "operation": "publish", "argument": "--unknown"})["ok"]
