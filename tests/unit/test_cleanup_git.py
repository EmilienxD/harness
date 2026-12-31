"""Cleanup inventory CLI, standalone skill packaging, upgrade from 1.2.7, and clean uninstall."""
from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from harness_cli.cli import main as cli_main
from harness_cli.installer import CatalogueInstaller, Target
from harness_cli.manifest import SupportStatus, discover, load_tool
from harness_cli.pi_packages import package_root
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore

PACKAGE_DIR = Path(__file__).parents[2] / "harness/productivity/cleanup-git"
SCRIPT = PACKAGE_DIR / "scripts/inventory.py"


def inventory(root):
    return load_script().collect(root)


def load_script():
    spec = importlib.util.spec_from_file_location("cleanup_inventory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gh_available(monkeypatch):
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: "gh" if name == "gh" else real_which(name))


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def env_without_gh(tmp_path: Path) -> dict[str, str]:
    """Build a subprocess environment with git available and gh excluded from PATH."""
    git_exe = shutil.which("git")
    assert git_exe is not None
    kept_dirs = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        directory = Path(entry)
        if any((directory / name).is_file() for name in ("gh", "gh.exe", "gh.cmd", "gh.bat")):
            continue
        kept_dirs.append(entry)
    git_dir = str(Path(git_exe).parent)
    if git_dir not in kept_dirs:
        kept_dirs.insert(0, git_dir)
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(kept_dirs)
    env["CODEX_HOME"] = str(tmp_path / "empty-codex-home")
    assert shutil.which("git", path=env["PATH"]) is not None
    assert shutil.which("gh", path=env["PATH"]) is None
    return env


def parse_toon_table_row(output: str, table_prefix: str, row_index: int = 0) -> dict[str, str]:
    header = next(line for line in output.splitlines() if line.startswith(table_prefix))
    columns = header.split("{", 1)[1].removesuffix("}:").split(",")
    rows = output.split(header + "\n", 1)[1].splitlines()
    cells = re.findall(r'"(?:\\.|[^"\\])*"|[^,]+', rows[row_index].strip())
    return {
        col: json.loads(cell) if cell.startswith('"') else cell
        for col, cell in zip(columns, cells, strict=True)
    }


def parse_toon_table(output: str, table_prefix: str) -> list[dict[str, str]]:
    header = next(line for line in output.splitlines() if line.startswith(table_prefix))
    count = int(header.split("[", 1)[1].split("]", 1)[0])
    columns = header.split("{", 1)[1].removesuffix("}:").split(",")
    rows = output.split(header + "\n", 1)[1].splitlines()[:count]
    parsed = []
    for row in rows:
        cells = re.findall(r'"(?:\\.|[^"\\])*"|[^,]+', row.strip())
        parsed.append({
            col: json.loads(cell) if cell.startswith('"') else cell
            for col, cell in zip(columns, cells, strict=True)
        })
    return parsed


def _parse_frontmatter(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if ":" in line and not line.startswith(" "):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


def test_inventory_output_uses_titled_toon_tables_and_preserves_nested_facts():
    facts = {
        "target": "main", "snapshot_consistent": True,
        "branches": [
            {"name": "merged", "merged_into_target": True, "reasons": []},
            {"name": "unfinished", "merged_into_target": None, "reasons": ["inspection-failed"]},
        ],
        "worktrees": [{"path": "/repo", "clean": False, "changes": [
            {"path": "a,b.txt", "status": "??"},
            {"path": "c.txt", "status": " M"},
        ]}],
    }
    assert load_script().render_inventory(facts) == (
        "# Git cleanup inventory\n"
        "target: main\n"
        "snapshot_consistent: true\n"
        "branches[2]{name,merged_into_target}:\n"
        "  merged,true\n"
        "  unfinished,null\n"
        "branch_details[2]:\n"
        "  - name: merged\n"
        "    reasons[0]:\n"
        "  - name: unfinished\n"
        "    reasons[1]: inspection-failed\n"
        "worktrees[1]{path,clean}:\n"
        "  /repo,false\n"
        "worktree_details[1]:\n"
        "  - path: /repo\n"
        "    changes[2]{path,status}:\n"
        '      "a,b.txt",??\n'
        '      c.txt," M"'
    )


@pytest.mark.parametrize("value,encoded", [
    ("true", '"true"'), ("05", '"05"'), ("+1e-6", '"+1e-6"'),
    ("", '""'), ("-topic", '"-topic"'), ("# title", '"# title"'),
    ("a[b]{c}", '"a[b]{c}"'), ("café.txt", "café.txt"),
    ('C:\\repo\\a,b".txt\n\t\r\b\f', '"C:\\\\repo\\\\a,b\\".txt\\n\\t\\r\\u0008\\u000c"'),
    (r"literal\n\b", '"literal\\\\n\\\\b"'),
])
def test_inventory_output_quotes_ambiguous_strings_and_escapes_file_names(value, encoded):
    assert load_script().render_inventory({"files": [value]}) == (
        "# Git cleanup inventory\nfiles[1]: " + encoded
    )


def test_script_emits_utf8_toon_with_bounded_and_full_file_entries(tmp_path):
    root = tmp_path / "répo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    for index in range(8):
        (root / f"café-{index}.txt").write_text("new\n")
    env = {**env_without_gh(tmp_path), "PYTHONIOENCODING": "ascii"}

    bounded = subprocess.run([sys.executable, str(SCRIPT)], cwd=root, capture_output=True, env=env)
    assert bounded.returncode == 0, bounded.stderr
    bounded_text = bounded.stdout.decode("utf-8")
    assert bounded_text.startswith("# Git cleanup inventory\n")
    assert "\r" not in bounded_text
    assert "    changes[5]{path,status,modified_at}:" in bounded_text
    assert all(f"café-{index}.txt,??," in bounded_text for index in range(5))
    wt = parse_toon_table_row(bounded_text, "worktrees[1]{")
    assert wt["clean"] == "false"
    assert wt["changes_count"] == "8"
    assert wt["changes_omitted"] == "3"

    full = subprocess.run([sys.executable, str(SCRIPT), "--all-files"], cwd=root, capture_output=True, env=env)
    assert full.returncode == 0, full.stderr
    full_text = full.stdout.decode("utf-8")
    assert full_text.startswith("# Git cleanup inventory\n")
    assert "\r" not in full_text
    assert "    changes[8]{path,status,modified_at}:" in full_text
    assert all(f"café-{index}.txt,??," in full_text for index in range(8))


def test_script_reports_local_merge_evidence_without_changing_refs(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(root, "branch", "merged")
    before = git(root, "show-ref")
    facts = inventory(root)
    branches = {b["name"]: b for b in facts["branches"]}
    assert branches["merged"]["merged_into_target"] is True
    assert branches["merged"]["decision"] == "eligible"
    assert branches["main"]["decision"] == "preserve"
    assert facts["github_status"] in {"unknown", "unavailable"}
    assert facts["common_dir"]
    assert facts["collected_at"]
    assert git(root, "show-ref") == before


def test_inventory_preserves_worktrees_with_local_files_locks_and_operations(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    (root / ".gitignore").write_text(".env\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    linked = tmp_path / "linked with spaces"
    git(root, "worktree", "add", "-b", "merged", str(linked))
    (linked / ".env").write_text("secret\n")
    git(root, "worktree", "lock", str(linked))
    git_dir = Path(git(linked, "rev-parse", "--absolute-git-dir"))
    (git_dir / "CHERRY_PICK_HEAD").write_text(git(root, "rev-parse", "HEAD") + "\n")
    facts = inventory(root)
    checkout = next(w for w in facts["worktrees"] if w["branch"] == "merged")
    assert checkout["locked"] is True
    assert checkout["status_known"] is True
    assert checkout["clean"] is False
    assert checkout["ignored"] == [{"path": ".env", "status": "!!"}]
    assert checkout["operations"] == ["cherry-pick"]
    assert checkout["removal_blockers"] == ["locked", "ignored-files", "operation-in-progress"]
    assert next(b for b in facts["branches"] if b["name"] == "merged")["decision"] == "preserve"


def test_failed_git_checks_remain_unknown_instead_of_clean_or_unmerged(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(root, "branch", "merged")
    module = load_script()
    real_run = subprocess.run

    def failed_checks(args, **kwargs):
        if args[:2] in (["git", "status"], ["git", "merge-base"]):
            return subprocess.CompletedProcess(args, 128, "", "inspection unavailable")
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", failed_checks)
    facts = module.collect(root)
    assert facts["worktrees"][0]["clean"] is None
    assert facts["worktrees"][0]["status_known"] is False
    assert "inspection-failed" in facts["worktrees"][0]["removal_blockers"]
    branch = next(b for b in facts["branches"] if b["name"] == "merged")
    assert branch["merged_into_target"] is None
    assert branch["decision"] == "unresolved"
    assert branch["errors"]
    assert facts["errors"]


def test_no_argument_inventory_includes_all_files_and_refreshes_every_branch(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "commit", "--allow-empty", "-m", "base")
    linked = tmp_path / "feature"
    git(root, "worktree", "add", "-b", "feature", str(linked))
    for index in range(65):
        (linked / f"file-{index}.txt").write_text("new\n")
    first = inventory(root)
    assert {b["name"] for b in first["branches"]} == {"feature", "main"}
    assert {w["branch"] for w in first["worktrees"]} == {"feature", "main"}
    feature = next(b for b in first["branches"] if b["name"] == "feature")
    checkout = next(w for w in first["worktrees"] if w["branch"] == "feature")
    assert len(checkout["changes"]) == 65
    assert checkout["changes_omitted"] == 0
    git(linked, "add", ".")
    git(linked, "commit", "-m", "unfinished work")
    (linked / "local.txt").write_text("later\n")
    second = inventory(linked)
    refreshed = next(b for b in second["branches"] if b["name"] == "feature")
    checkout = next(w for w in second["worktrees"] if w["branch"] == "feature")
    assert refreshed["head"] != feature["head"]
    assert refreshed["merged_into_target"] is False
    assert refreshed["target_comparison"] == {"ahead": 1, "behind": 0}
    assert [(p["path"], p["status"]) for p in checkout["changes"]] == [("local.txt", "??")]
    assert checkout["changes"][0]["modified_at"]
    assert checkout["current"] is True
    assert checkout["changes_omitted"] == 0


def test_protected_and_dependent_branches_are_preserved_even_when_merged(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    for name in ("release/1", "keep/topic", "retained", "parent", "child", "merged"):
        git(root, "branch", name)
    git(root, "config", "branch.retained.deleteMerged", "false")
    git(root, "config", "branch.keep/topic.deleteMerged", "false")
    git(root, "branch", "--set-upstream-to=parent", "child")
    facts = inventory(root)
    branches = {b["name"]: b for b in facts["branches"]}
    for name in ("main", "release/1", "keep/topic", "retained", "parent"):
        assert branches[name]["decision"] == "preserve"
        assert branches[name]["reasons"]
    assert branches["parent"]["dependents"] == ["child"]
    assert branches["merged"]["decision"] == "eligible"


def test_merged_pr_does_not_authorize_deleting_later_local_commits(tmp_path, monkeypatch):
    gh_available(monkeypatch)
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "commit", "--allow-empty", "-m", "base")
    git(root, "switch", "-c", "feature")
    (root / "feature.txt").write_text("landed\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "feature")
    merged_head = git(root, "rev-parse", "HEAD")
    git(root, "switch", "main")
    git(root, "merge", "--squash", "feature")
    git(root, "commit", "-m", "squashed feature")
    git(root, "switch", "feature")
    git(root, "commit", "--allow-empty", "-m", "later work")
    git(root, "switch", "main")
    module = load_script()
    real_run = subprocess.run

    def github(args, **kwargs):
        if args[0] != "gh":
            return real_run(args, **kwargs)
        if args[1:3] == ["repo", "view"]:
            return subprocess.CompletedProcess(args, 0, "fixture/repo\n", "")
        query = parse_qs(urlsplit(args[-1]).query)
        if query.get("head") != ["fixture:feature"]:
            return subprocess.CompletedProcess(args, 0, "[[]]", "")
        pr = {"number": 10, "state": "closed", "merged_at": "2026-01-01T00:00:00Z",
              "head": {"ref": "feature", "sha": merged_head, "repo": {"full_name": "fixture/repo"}},
              "base": {"ref": "main", "repo": {"full_name": "fixture/repo"}}}
        fork = {**pr, "number": 11, "head": {"ref": "feature", "sha": merged_head, "repo": {"full_name": "fork/repo"}}}
        return subprocess.CompletedProcess(args, 0, json.dumps([[pr, fork]]), "")

    monkeypatch.setattr(subprocess, "run", github)
    facts = module.collect(root)
    branch = next(b for b in facts["branches"] if b["name"] == "feature")
    assert branch["merged_into_target"] is False
    assert branch["decision"] == "unresolved"
    assert branch["pr_status"] == "collected"
    assert [pr["number"] for pr in branch["pull_requests"]] == [10]
    assert branch["pull_requests"][0]["local_head_matches"] is False


def test_bare_repository_inventory_preserves_its_root_worktree(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-b", "main")
    git(source, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    bare = tmp_path / "bare.git"
    git(source, "clone", "--bare", str(source), str(bare))
    linked = tmp_path / "linked"
    git(bare, "worktree", "add", "-b", "feature", str(linked))
    facts = inventory(bare)
    root = next(w for w in facts["worktrees"] if w["bare"])
    assert "bare" in root["removal_blockers"]
    assert [b["name"] for b in facts["branches"]] == ["feature", "main"]
    assert next(b for b in facts["branches"] if b["name"] == "feature")["decision"] == "preserve"


def test_inventory_detects_branch_changes_during_collection(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    git(root, "commit", "--allow-empty", "-m", "base")
    git(root, "branch", "merged")
    git(root, "switch", "-c", "new")
    git(root, "commit", "--allow-empty", "-m", "new work")
    new_head = git(root, "rev-parse", "HEAD")
    git(root, "switch", "main")
    module = load_script()
    real_run = subprocess.run
    moved = False

    def concurrent_change(args, **kwargs):
        nonlocal moved
        if args[:2] == ["git", "merge-base"] and not moved:
            moved = True
            change = real_run(["git", "branch", "-f", "merged", new_head], cwd=root, capture_output=True)
            assert change.returncode == 0
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", concurrent_change)
    facts = module.collect(root)
    assert facts["snapshot_consistent"] is False
    merged = next(b for b in facts["branches"] if b["name"] == "merged")
    assert merged["decision"] == "unresolved"
    assert "snapshot-changed" in merged["reasons"]


def test_malformed_github_data_is_unknown_and_does_not_hide_local_inventory(tmp_path, monkeypatch):
    gh_available(monkeypatch)
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(root, "branch", "merged")
    module = load_script()
    real_run = subprocess.run

    def malformed_response(args, **kwargs):
        if args[0] != "gh":
            return real_run(args, **kwargs)
        response = "fixture/repo\n" if args[1:3] == ["repo", "view"] else '[{"message":"unexpected response"}]'
        return subprocess.CompletedProcess(args, 0, response, "")

    monkeypatch.setattr(subprocess, "run", malformed_response)
    facts = module.collect(root)
    assert facts["github_status"] == "unknown"
    branch = next(b for b in facts["branches"] if b["name"] == "merged")
    assert branch["pr_status"] == "unknown"
    assert branch["decision"] == "unresolved"
    assert branch["merged_into_target"] is True


def test_broken_worktree_cannot_borrow_its_parent_repository_clean_status(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    linked = root / "linked"
    git(root, "worktree", "add", "-b", "feature", str(linked))
    (linked / ".git").unlink()
    facts = inventory(root)
    checkout = next(w for w in facts["worktrees"] if w["branch"] == "feature")
    assert checkout["status_known"] is False
    assert checkout["clean"] is None
    assert "inspection-failed" in checkout["removal_blockers"]
    assert checkout["errors"]


def test_large_untracked_inventories_stay_bounded_with_an_omitted_count(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    for index in range(80):
        (root / f"generated-{index}.txt").write_text("x\n")
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env_without_gh(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    context = result.stdout
    assert "    changes[5]{path,status,modified_at}:" in context
    wt = parse_toon_table_row(context, "worktrees[1]{")
    assert wt["clean"] == "false"
    assert wt["changes_count"] == "80"
    assert wt["changes_omitted"] == "75"
    assert "removal_blockers[2]: current-worktree,local-changes" in context


def test_cleanup_git_manifest_and_standalone_skill_directory(tmp_path):
    tool = discover()["cleanup-git"]
    assert tool.version == "2.2.0"
    assert tool.requires == ("git",)
    assert not tool.dependencies
    assert not tool.actions
    for platform in (Platform.CLAUDE, Platform.CHATGPT, Platform.PI, Platform.ANTIGRAVITY):
        support = tool.support_for(platform)
        assert support.status is SupportStatus.SUPPORTED
        assert tool.fragment_for(platform) == {}

    expected_skill_files = [
        ("skills", "cleanup-git/SKILL.md"),
        ("skills", "cleanup-git/scripts/inventory.py"),
    ]
    assert [(f.root, f.dest) for f in tool.expand(Platform.CLAUDE, "project")] == expected_skill_files
    assert [(f.root, f.dest) for f in tool.expand(Platform.PI, "project")] == expected_skill_files
    assert [(f.root, f.dest) for f in tool.expand(Platform.ANTIGRAVITY, "project")] == expected_skill_files
    assert [(f.root, f.dest) for f in tool.expand(Platform.CHATGPT, "project")] == [
        *expected_skill_files,
        ("skills", "cleanup-git/agents/openai.yaml"),
    ]

    for retired in (
        "cleanup_git.py",
        "cleanup_git_hook.py",
        "cleanup_git_pi.py",
        "claude",
        "pi",
        "chatgpt/hooks.fragment.json",
    ):
        assert not (PACKAGE_DIR / retired).exists(), f"retired path still present: {retired}"

    frontmatter = _parse_frontmatter(PACKAGE_DIR / "SKILL.md")
    assert frontmatter["name"] == "cleanup-git"
    assert frontmatter["disable-model-invocation"] == "true"
    openai_yaml = (PACKAGE_DIR / "chatgpt/openai.yaml").read_text(encoding="utf-8")
    assert "allow_implicit_invocation: false" in openai_yaml

    # Standalone skill directory (SKILL.md + scripts/inventory.py only) is self-sufficient for #40.
    standalone = tmp_path / "standalone skills" / "cleanup-git"
    (standalone / "scripts").mkdir(parents=True)
    shutil.copy2(PACKAGE_DIR / "SKILL.md", standalone / "SKILL.md")
    shutil.copy2(SCRIPT, standalone / "scripts/inventory.py")

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(repo, "branch", "merged")
    run = subprocess.run(
        [sys.executable, str(standalone / "scripts/inventory.py")],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env_without_gh(tmp_path),
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.startswith("# Git cleanup inventory\n")
    branches = {row["name"]: row for row in parse_toon_table(run.stdout, "branches[")}
    assert branches["merged"]["decision"] == "eligible"
    assert branches["main"]["decision"] == "preserve"


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI])
def test_installed_script_subprocess_across_nested_paths_spaces_and_repo_states(tmp_path, platform):
    workspace = tmp_path / "workspace with spaces"
    root = workspace / "repo with spaces"
    root.mkdir(parents=True)
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    (root / ".gitignore").write_text(".env\n.claude/\n.agents/\n.pi/\n")
    (root / "tracked.txt").write_text("original\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "base")

    # Rewritten-history (squash-merged) branch.
    git(root, "switch", "-c", "squashed")
    (root / "squash.txt").write_text("squashed content\n", encoding="utf-8")
    git(root, "add", "squash.txt")
    git(root, "commit", "-m", "squash feature")
    git(root, "switch", "main")
    git(root, "merge", "--squash", "squashed")
    git(root, "commit", "-m", "apply squashed feature")

    # Clean merged, protected, policy-protected, and divergent branches.
    git(root, "branch", "merged-clean")
    git(root, "branch", "release/1.0")
    git(root, "branch", "policy-keep")
    git(root, "config", "branch.policy-keep.deleteMerged", "false")
    git(root, "switch", "-c", "divergent")
    (root / "divergent.txt").write_text("ahead\n", encoding="utf-8")
    git(root, "add", "divergent.txt")
    git(root, "commit", "-m", "divergent commit")
    git(root, "switch", "main")

    # Linked worktree with spaces, lock, dirty tracked/untracked/ignored files, submodule, and ongoing operation.
    sub_origin = tmp_path / "sub origin"
    sub_origin.mkdir()
    git(sub_origin, "init", "-b", "main")
    git(sub_origin, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "sub")

    linked = workspace / "linked wt with spaces"
    git(root, "worktree", "add", "-b", "wt-branch", str(linked))
    subprocess.run(
        ["git", "-C", str(linked), "-c", "protocol.file.allow=always", "submodule", "add", str(sub_origin), "vendor/sub"],
        check=True,
        capture_output=True,
    )
    (linked / "tracked.txt").write_text("dirty edit\n", encoding="utf-8")
    (linked / "untracked.txt").write_text("untracked\n", encoding="utf-8")
    (linked / ".env").write_text("secret=1\n", encoding="utf-8")
    git(root, "worktree", "lock", "--reason", "in active review", str(linked))
    linked_git_dir = Path(git(linked, "rev-parse", "--absolute-git-dir"))
    (linked_git_dir / "MERGE_HEAD").write_text(git(root, "rev-parse", "HEAD") + "\n", encoding="utf-8")

    # Install cleanup-git into the repository with spaces.
    tool = load_tool(PACKAGE_DIR)
    target = Target.for_project(root, platform)
    installer = CatalogueInstaller({tool.name: tool}, target, ReceiptStore.load(tmp_path / "receipts.json"))
    installer.reconcile({tool.name})
    installed_script = target.destination_path("skills", "cleanup-git/scripts/inventory.py")
    assert installed_script.is_file()
    assert not (target.install_root / "hooks").exists()

    # Nested directory with spaces inside the repository.
    nested = root / "nested dir" / "deep sub dir"
    nested.mkdir(parents=True)

    # Snapshot repository state before running inventory to assert zero mutation.
    refs_before = git(root, "show-ref")
    worktrees_before = git(root, "worktree", "list", "--porcelain")
    main_status_before = git(root, "status", "--porcelain=v1", "--ignored=matching")
    linked_status_before = git(linked, "status", "--porcelain=v1", "--ignored=matching")
    tracked_bytes_before = (root / "tracked.txt").read_bytes()
    linked_bytes_before = (linked / "tracked.txt").read_bytes()

    env = env_without_gh(tmp_path)
    first = subprocess.run(
        [sys.executable, str(installed_script)],
        cwd=nested,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert first.returncode == 0, first.stderr
    assert first.stdout.startswith("# Git cleanup inventory\n")
    assert "snapshot_consistent: true\n" in first.stdout
    assert "github_status: unavailable\n" in first.stdout

    # Verify zero mutations by inventory.
    assert git(root, "show-ref") == refs_before
    assert git(root, "worktree", "list", "--porcelain") == worktrees_before
    assert git(root, "status", "--porcelain=v1", "--ignored=matching") == main_status_before
    assert git(linked, "status", "--porcelain=v1", "--ignored=matching") == linked_status_before
    assert (root / "tracked.txt").read_bytes() == tracked_bytes_before
    assert (linked / "tracked.txt").read_bytes() == linked_bytes_before

    branches = {row["name"]: row for row in parse_toon_table(first.stdout, "branches[")}
    assert branches["merged-clean"]["decision"] == "eligible"
    assert branches["merged-clean"]["merged_into_target"] == "true"
    assert branches["divergent"]["decision"] == "unresolved"
    assert branches["divergent"]["merged_into_target"] == "false"
    assert branches["squashed"]["decision"] == "unresolved"
    assert branches["squashed"]["merged_into_target"] == "false"
    # Unavailable gh must never make squashed or divergent look merged.
    assert branches["squashed"]["pr_status"] == "unavailable"
    for protected_name in ("main", "release/1.0", "policy-keep", "wt-branch"):
        assert branches[protected_name]["decision"] == "preserve"

    worktrees = {row["branch"]: row for row in parse_toon_table(first.stdout, "worktrees[")}
    assert worktrees["main"]["current"] == "true"
    assert worktrees["wt-branch"]["locked"] == "true"
    assert worktrees["wt-branch"]["clean"] == "false"
    assert worktrees["wt-branch"]["has_submodules"] == "true"
    assert "operations[1]: merge" in first.stdout
    assert "locked,local-changes,ignored-files,operation-in-progress,submodules" in first.stdout

    # Post-inventory change: new commit arrives on merged-clean; refreshed run must flip it out of eligible.
    git(root, "switch", "merged-clean")
    (root / "later.txt").write_text("arrived after scan\n", encoding="utf-8")
    git(root, "add", "later.txt")
    git(root, "commit", "-m", "post-inventory work")
    git(root, "switch", "main")

    refreshed = subprocess.run(
        [sys.executable, str(installed_script)],
        cwd=nested,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert refreshed.returncode == 0, refreshed.stderr
    branches_after = {row["name"]: row for row in parse_toon_table(refreshed.stdout, "branches[")}
    assert branches_after["merged-clean"]["head"] != branches["merged-clean"]["head"]
    assert branches_after["merged-clean"]["merged_into_target"] == "false"
    assert branches_after["merged-clean"]["decision"] == "unresolved"

    # Clean uninstall removes script and skill directory.
    installer.reconcile(set())
    assert not installed_script.exists()
    assert not target.destination_path("skills", "cleanup-git/SKILL.md").exists()


def test_installed_script_missing_target_invalid_args_and_non_git_dir(tmp_path):
    env = env_without_gh(tmp_path)

    # Missing target (no origin/HEAD, main, or master).
    repo = tmp_path / "no-target"
    repo.mkdir()
    git(repo, "init", "-b", "custom-topic")
    git(repo, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(repo, "branch", "other-topic")
    missing_target = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert missing_target.returncode == 0, missing_target.stderr
    assert "target: null\n" in missing_target.stdout
    assert "target_oid: null\n" in missing_target.stdout
    branches = {row["name"]: row for row in parse_toon_table(missing_target.stdout, "branches[")}
    assert branches["custom-topic"]["decision"] == "preserve"
    assert branches["other-topic"]["decision"] == "unresolved"
    assert "target-unresolved,merge-not-proven" in missing_target.stdout

    # Unknown argument exits non-zero with structured TOON error.
    bad_args = subprocess.run(
        [sys.executable, str(SCRIPT), "--unknown"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert bad_args.returncode == 1
    assert bad_args.stderr.startswith("# Git cleanup inventory\nerror:")

    # Outside any Git repository exits non-zero with structured TOON error.
    non_git = tmp_path / "not-a-repo"
    non_git.mkdir()
    outside = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=non_git,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert outside.returncode == 1
    assert outside.stderr.startswith("# Git cleanup inventory\nerror:")


def _stage_previous_1_2_7(tmp_path: Path):
    """Build a synthetic 1.2.7 cleanup-git package matching the pre-#37 layout."""
    prev = tmp_path / "prev-cleanup-git-1.2.7"
    (prev / "claude").mkdir(parents=True)
    (prev / "chatgpt").mkdir(parents=True)
    (prev / "pi").mkdir(parents=True)
    (prev / "harness.toml").write_text(
        'name = "cleanup-git"\n'
        'version = "1.2.7"\n'
        'description = "Explain every local branch and worktree before confirming cleanup"\n'
        'requires = ["git"]\n'
        'dependencies = [{ name = "pi-transport", version = ">=1.0.0,<2.0.0", lifecycle = "coupled", platforms = ["pi"] }]\n\n'
        '[platforms.pi]\nstatus = "supported"\n\n'
        '[platforms.claude]\nstatus = "supported"\nfragment = "claude/settings.fragment.json"\n\n'
        '[platforms.chatgpt]\nstatus = "supported"\nfragment = "chatgpt/hooks.fragment.json"\n\n'
        '[[files]]\nsrc = "SKILL.md"\ndest = "cleanup-git/SKILL.md"\nroot = "skills"\n\n'
        '[[files]]\nsrc = "cleanup_git_hook.py"\ndest = "cleanup_git_hook.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "cleanup_git_hook.py"\ndest = "cleanup_git_hook.py"\nroot = "support"\nplatforms = ["pi"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "cleanup_git.py"\ndest = "cleanup_git.py"\nroot = "hooks"\nplatforms = ["claude", "chatgpt"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "cleanup_git.py"\ndest = "cleanup_git.py"\nroot = "support"\nplatforms = ["pi"]\nexecutable = true\n\n'
        '[[files]]\nsrc = "cleanup_git.py"\ndest = "cleanup-git/cleanup_git.py"\nroot = "skills"\nexecutable = true\n\n'
        '[[files]]\nsrc = "chatgpt/openai.yaml"\ndest = "cleanup-git/agents/openai.yaml"\nroot = "skills"\nplatforms = ["chatgpt"]\n\n'
        '[[files]]\nsrc = "pi/extension.ts"\ndest = ".harness-cleanup-git/index.ts"\nroot = "extensions"\nplatforms = ["pi"]\n\n'
        '[[files]]\nsrc = "cleanup_git_pi.py"\ndest = "cleanup_git_pi.py"\nroot = "support"\nplatforms = ["pi"]\n',
        encoding="utf-8",
    )
    (prev / "SKILL.md").write_text("---\nname: cleanup-git\ndescription: Previous 1.2.7.\ndisable-model-invocation: true\n---\n", encoding="utf-8")
    (prev / "cleanup_git.py").write_text("# legacy 1.2.7 collector\n", encoding="utf-8")
    (prev / "cleanup_git_hook.py").write_text("# legacy 1.2.7 hook\n", encoding="utf-8")
    (prev / "cleanup_git_pi.py").write_text("# legacy 1.2.7 pi helper\n", encoding="utf-8")
    (prev / "pi/extension.ts").write_text("export default function () {}\n", encoding="utf-8")
    (prev / "chatgpt/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n", encoding="utf-8")
    (prev / "claude/settings.fragment.json").write_text(
        json.dumps({
            "hooks": {
                "UserPromptSubmit": [{
                    "hooks": [{
                        "type": "command",
                        "command": "${PYTHON}",
                        "args": ["${HOOKS_DIR}/cleanup_git_hook.py", "--claude"],
                        "timeout": 600,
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
                        "command": '${PYTHON} "${HOOKS_DIR}/cleanup_git_hook.py" --chatgpt',
                        "timeout": 600,
                    }]
                }]
            }
        }),
        encoding="utf-8",
    )
    return load_tool(prev)


def _seed_unrelated_state(project: Path, home: Path, pi_agent: Path, platform: Platform, scope: str) -> tuple[Path, str, Path, dict]:
    if platform is Platform.CLAUDE:
        base = (project / ".claude") if scope == "project" else (home / ".claude")
        skill = base / "skills/personal/SKILL.md"
        settings = base / "settings.json"
        settings_obj = {
            "env": {"KEEP_ME": "1"},
            "hooks": {
                "PreToolUse": [{
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "/user/personal-hook.sh"}],
                }]
            },
        }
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
            },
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
def test_cleanup_git_upgrades_from_1_2_7_and_uninstalls_cleanly(tmp_path, monkeypatch, capsys, platform, scope):
    project = tmp_path / "project"
    project.mkdir()
    git(project, "init", "-b", "main")
    git(project, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    home = tmp_path / "home"
    home.mkdir()
    pi_agent = tmp_path / "pi-agent"
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_agent))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: home))

    personal_skill, personal_body, settings_path, expected_settings = _seed_unrelated_state(
        project, home, pi_agent, platform, scope
    )

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["cleanup-git"] = replace(_stage_previous_1_2_7(tmp_path), requires=())

    common = [
        *(["--root", str(project)] if scope == "project" else []),
        "--platform", platform.value,
        "--scope", scope,
        "--json",
    ]

    # 1. Install previous 1.2.7 version.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "cleanup-git", *common]) == 0
    install_result = json.loads(capsys.readouterr().out)
    assert install_result["ok"] is True

    target = Target.for_user(platform) if scope == "user" else Target.for_project(project, platform)
    if platform in (Platform.CLAUDE, Platform.CHATGPT):
        assert target.destination_path("hooks", "cleanup_git_hook.py").is_file()
        assert target.destination_path("hooks", "cleanup_git.py").is_file()
        assert target.destination_path("skills", "cleanup-git/cleanup_git.py").is_file()
        assert "cleanup_git_hook.py" in settings_path.read_text(encoding="utf-8")
    else:
        assert (package_root(target.install_root, "cleanup-git") / "extensions/.harness-cleanup-git/index.ts").is_file()
        assert (package_root(target.install_root, "pi-transport") / "harness/pi-transport/transport.ts").is_file()

    # 2. Upgrade from 1.2.7 to 2.2.0.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    upgrade_result = json.loads(capsys.readouterr().out)
    assert upgrade_result["ok"] is True
    changes = upgrade_result["results"][0]["changes"]
    assert {"action": "upgrade", "package": "cleanup-git", "reason": "1.2.7 -> 2.2.0"} in changes
    if platform is Platform.PI:
        assert any(c["action"] == "remove" and c["package"] == "pi-transport" for c in changes)

    installed_skill = target.destination_path("skills", "cleanup-git/SKILL.md")
    installed_script = target.destination_path("skills", "cleanup-git/scripts/inventory.py")
    assert installed_skill.read_bytes() == (PACKAGE_DIR / "SKILL.md").read_bytes()
    assert installed_script.read_bytes() == SCRIPT.read_bytes()

    # Old hooks, fragments, duplicated scripts, Pi extension/package, and unreferenced pi-transport are gone.
    assert not target.destination_path("skills", "cleanup-git/cleanup_git.py").exists()
    if platform in (Platform.CLAUDE, Platform.CHATGPT):
        assert not target.destination_path("hooks", "cleanup_git_hook.py").exists()
        assert not target.destination_path("hooks", "cleanup_git.py").exists()
        assert "cleanup_git_hook.py" not in settings_path.read_text(encoding="utf-8")
    else:
        assert not package_root(target.install_root, "cleanup-git").exists()
        assert not package_root(target.install_root, "pi-transport").exists()
        assert "harness-pi-cleanup-git" not in settings_path.read_text(encoding="utf-8")
        assert "harness-pi-pi-transport" not in settings_path.read_text(encoding="utf-8")

    # Unrelated settings and user skills survived untouched.
    assert personal_skill.read_text(encoding="utf-8") == personal_body
    assert json.loads(settings_path.read_text(encoding="utf-8")) == expected_settings

    # Installed script works directly via subprocess after upgrade.
    run = subprocess.run(
        [sys.executable, str(installed_script)],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env_without_gh(tmp_path),
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.startswith("# Git cleanup inventory\n")

    # 3. Clean uninstall removes cleanup-git completely and preserves unrelated state.
    assert cli_main(["uninstall", "cleanup-git", *common]) == 0
    uninstall_result = json.loads(capsys.readouterr().out)
    assert uninstall_result["ok"] is True
    assert uninstall_result["results"][0]["changes"] == [
        {"action": "remove", "package": "cleanup-git", "reason": ""}
    ]
    assert not installed_skill.exists()
    assert not installed_script.exists()
    assert not installed_skill.parent.exists()
    assert personal_skill.read_text(encoding="utf-8") == personal_body
    assert json.loads(settings_path.read_text(encoding="utf-8")) == expected_settings


def test_pi_upgrade_from_1_2_7_preserves_pi_transport_for_coinstalled_consumer(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    pi_agent = tmp_path / "pi-agent"
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_agent))

    current_catalogue = {name: replace(tool, requires=()) for name, tool in discover().items()}
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["cleanup-git"] = replace(_stage_previous_1_2_7(tmp_path), requires=())
    common = ["--root", str(project), "--platform", "pi", "--scope", "project", "--json"]

    # Install 1.2.7 cleanup-git alongside another pi-transport consumer (command-guard).
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: previous_catalogue)
    assert cli_main(["install", "cleanup-git", "command-guard", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    platform_root = project / ".pi"
    assert (package_root(platform_root, "cleanup-git") / "extensions/.harness-cleanup-git/index.ts").is_file()
    assert (package_root(platform_root, "command-guard") / "extensions/.harness-command-guard/index.ts").is_file()
    assert (package_root(platform_root, "pi-transport") / "harness/pi-transport/transport.ts").is_file()

    # Upgrade to 2.0.0: cleanup-git moves to standalone skill, while command-guard and pi-transport survive.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: current_catalogue)
    assert cli_main(["upgrade", *common]) == 0
    upgrade_result = json.loads(capsys.readouterr().out)
    assert upgrade_result["ok"] is True
    assert not package_root(platform_root, "cleanup-git").exists()
    assert (platform_root / "skills/cleanup-git/SKILL.md").is_file()
    assert (platform_root / "skills/cleanup-git/scripts/inventory.py").is_file()
    assert (package_root(platform_root, "command-guard") / "extensions/.harness-command-guard/index.ts").is_file()
    assert (package_root(platform_root, "pi-transport") / "harness/pi-transport/transport.ts").is_file()

    # Uninstall cleanup-git: command-guard and pi-transport still survive.
    assert cli_main(["uninstall", "cleanup-git", *common]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not (platform_root / "skills/cleanup-git").exists()
    assert (package_root(platform_root, "command-guard") / "extensions/.harness-command-guard/index.ts").is_file()
    assert (package_root(platform_root, "pi-transport") / "harness/pi-transport/transport.ts").is_file()


def test_sandbox_access_errors_classify_by_error_code_not_locale_text(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    sibling = tmp_path / "wt-merged"
    git(root, "worktree", "add", "-b", "feat/merged", str(sibling))

    module = load_script()
    real_run = subprocess.run
    sibling_resolved = sibling.resolve()

    def sandboxed_run(args, **kwargs):
        cwd = Path(kwargs.get("cwd", root)).resolve()
        if args[:3] == ["git", "worktree", "list"]:
            proc = real_run(args, **kwargs)
            # Simulate git reporting sibling worktree as prunable inside a workspace-scoped sandbox.
            patched = proc.stdout.replace(
                f"branch refs/heads/feat/merged\0\0",
                "branch refs/heads/feat/merged\0prunable gitdir file points to non-existent location\0\0",
            )
            return subprocess.CompletedProcess(args, 0, patched, proc.stderr)
        if cwd == sibling_resolved:
            err = OSError(13, "Nom de répertoire non valide")
            err.winerror = 267
            raise err
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", sandboxed_run)
    facts = module.collect(root, include_github=False)
    assert facts["access_restricted"] is True
    wt = next(w for w in facts["worktrees"] if w["branch"] == "feat/merged")
    assert wt["exists"] is True
    assert wt["access_restricted"] is True
    assert wt["status_known"] is False
    assert wt["clean"] is None
    assert "access-restricted" in wt["removal_blockers"]
    assert "inspection-failed" in wt["removal_blockers"]
    assert "missing-or-prunable" not in wt["removal_blockers"]


def test_codex_trust_is_opt_in_and_scoped_and_no_github_skips_gh(tmp_path, monkeypatch):
    root = tmp_path / "workspace" / "repo"
    root.mkdir(parents=True)
    git(root, "init", "-b", "main")
    git(root, "-c", "user.name=F", "-c", "user.email=f@example.invalid", "commit", "--allow-empty", "-m", "base")
    git(root, "branch", "merged")

    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    missing_sibling = tmp_path / "workspace" / "removed-wt"
    unrelated_missing = tmp_path / "somewhere-else" / "unrelated-project"
    (codex_home / "config.toml").write_text(
        f'[projects.{json.dumps(str(missing_sibling))}]\ntrust_level = "trusted"\n\n'
        f'[projects.{json.dumps(str(unrelated_missing))}]\ntrust_level = "trusted"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("CODEX_HOME", str(codex_home))

    gh_calls: list[list[str]] = []
    gh_available(monkeypatch)
    real_run = subprocess.run

    def spy_run(args, **kwargs):
        if args[0] == "gh":
            gh_calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, "acme/repo\n", "")
        return real_run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy_run)
    module = load_script()

    # Default run skips ~/.codex/config.toml completely; --no-github skips gh completely.
    default_facts = module.collect(root, include_github=False)
    assert default_facts["github_status"] == "skipped"
    assert default_facts["missing_trust_entries"] == []
    assert gh_calls == []
    assert all(b["pr_status"] == "skipped" for b in default_facts["branches"])

    # Opt-in --include-codex-trust includes repo-neighborhood missing entries and excludes unrelated paths.
    trust_facts = module.collect(root, include_github=False, include_codex_trust=True)
    assert [entry["path"] for entry in trust_facts["missing_trust_entries"]] == [str(missing_sibling)]

    # CLI flags combine cleanly.
    env = {**os.environ, "CODEX_HOME": str(codex_home)}
    cli_run = subprocess.run(
        [sys.executable, str(SCRIPT), "--no-github", "--all-files", "--include-codex-trust"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert cli_run.returncode == 0, cli_run.stderr
    assert "github_status: skipped\n" in cli_run.stdout
    assert "removed-wt" in cli_run.stdout
    assert "unrelated-project" not in cli_run.stdout
