"""Pre-archive install to post-archive receipt-driven uninstall across all providers."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from harness_cli.cli import main
from harness_cli.host_actions import PreparedAction
from harness_cli.manifest import SupportStatus, discover, load_tool
from harness_cli.pi_packages import package_root
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore

ROOT = Path(__file__).resolve().parents[2]
ARCHIVED_TOOLS = (
    "prefer-edit-tool",
    "prefer-read-tool",
    "report-gotchas",
    "on-edit-block",
    "on-edit-reminder",
    "on-read-reminder",
    "test-workflows",
    "commit",
)
ARCHIVED_INTERNAL = ("path-guard-common", "pi-path-guards", "pi-issue-workflows")
RETAINED_TOOLS = ("command-guard", "prefer-fewer-comments", "caveman")


def _pre_archive_catalogue() -> dict:
    available = {
        name: replace(tool, requires=())
        for name, tool in discover().items()
    }
    for name in (*ARCHIVED_TOOLS, *ARCHIVED_INTERNAL):
        tool = load_tool(ROOT / "harness/archived" / name)
        available[tool.name] = replace(tool, requires=())
    return available


def _seed_unrelated_settings(project: Path, platform: Platform) -> None:
    if platform is Platform.CLAUDE:
        settings = project / ".claude/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(
            json.dumps({
                "env": {"PERSONAL_FLAG": "keep"},
                "hooks": {
                    "PreToolUse": [{
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "/user/personal-hook.sh"}],
                    }]
                },
            }),
            encoding="utf-8",
        )
    elif platform is Platform.CHATGPT:
        settings = project / ".codex/hooks.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(
            json.dumps({
                "hooks": {
                    "PreToolUse": [{
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "/user/personal-codex-hook.sh"}],
                    }]
                },
            }),
            encoding="utf-8",
        )
    else:
        settings = project / ".pi/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(
            json.dumps({"theme": "personal", "packages": ["./personal"]}),
            encoding="utf-8",
        )


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI])
def test_pre_archive_install_to_post_archive_uninstall_preserves_user_state(
    tmp_path, monkeypatch, capsys, platform
):
    project = tmp_path / "project"
    project.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))

    host_installed: set[str] = set()
    host_removed: list[str] = []

    def apply_action(prepared):
        host_installed.add(str(prepared.action.data.get("package", prepared.action.type)))

    def uninstall_action(action):
        key = str(action.data.get("package", action.type))
        host_installed.discard(key)
        host_removed.append(key)

    monkeypatch.setattr("harness_cli.installer.prepare_host_action", lambda action: PreparedAction(action))
    monkeypatch.setattr(
        "harness_cli.installer.host_action_is_installed",
        lambda action: str(action.data.get("package", action.type)) in host_installed,
    )
    monkeypatch.setattr(
        "harness_cli.installer.host_action_is_current",
        lambda action: str(action.data.get("package", action.type)) in host_installed,
    )
    monkeypatch.setattr("harness_cli.installer.apply_host_action", apply_action)
    monkeypatch.setattr("harness_cli.installer.uninstall_host_action", uninstall_action)

    _seed_unrelated_settings(project, platform)

    pre_archive = _pre_archive_catalogue()
    retired_for_platform = sorted(
        name
        for name in ARCHIVED_TOOLS
        if pre_archive[name].support_for(platform).status is SupportStatus.SUPPORTED
    )
    assert retired_for_platform, f"expected retired tools supporting {platform.value}"

    # 1. Install all supported retired tools alongside retained tools using the pre-archive catalogue.
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: pre_archive)
    assert main([
        "install",
        *retired_for_platform,
        *RETAINED_TOOLS,
        "--root",
        str(project),
        "--platform",
        platform.value,
        "--json",
    ]) == 0
    install_result = json.loads(capsys.readouterr().out)
    assert install_result["ok"] is True

    # Edit starter guard policies (both retired and retained) to verify user policy edits survive.
    retired_policy = project / ".harness/guards/on-edit-block.toml"
    retained_policy = project / ".harness/guards/command-guard.toml"
    assert retired_policy.is_file()
    assert retained_policy.is_file()
    edited_retired_policy = retired_policy.read_text(encoding="utf-8") + "\n# User retired guard policy\n"
    edited_retained_policy = retained_policy.read_text(encoding="utf-8") + "\n# User retained guard policy\n"
    retired_policy.write_text(edited_retired_policy, encoding="utf-8")
    retained_policy.write_text(edited_retained_policy, encoding="utf-8")

    # 2. Switch to the post-archive catalogue.
    post_archive = {name: replace(tool, requires=()) for name, tool in discover().items()}
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda **kwargs: post_archive)

    # list excludes all eight retired tools and exposes 54 selectable tools.
    assert main(["list", "--root", str(project), "--json"]) == 0
    catalog_list = json.loads(capsys.readouterr().out)
    available_names = {pkg["name"] for pkg in catalog_list["packages"] if pkg["available"]}
    assert len(available_names) == 54
    assert set(ARCHIVED_TOOLS).isdisjoint(available_names)
    assert set(ARCHIVED_INTERNAL).isdisjoint(available_names)

    # list --installed surfaces previously installed retired tools as unavailable.
    assert main([
        "list", "--installed", "--root", str(project), "--platform", platform.value, "--json",
    ]) == 0
    installed_list = json.loads(capsys.readouterr().out)
    by_name = {pkg["name"]: pkg for pkg in installed_list["packages"]}
    for name in retired_for_platform:
        assert by_name[name]["available"] is False
    for name in RETAINED_TOOLS:
        assert by_name[name]["available"] is True

    # New installs of any archived tool fail without mutating receipts or files.
    receipts_before = (state / "receipts.json").read_bytes()
    for name in ARCHIVED_TOOLS:
        assert main([
            "install", name, "--root", str(project), "--platform", platform.value, "--json",
        ]) == 1
        err = json.loads(capsys.readouterr().out)
        assert err["ok"] is False
        assert "unknown catalogue package" in err["error"]["message"]
    assert (state / "receipts.json").read_bytes() == receipts_before

    # Upgrade succeeds while archived tools are still installed and does not reinstall anything archived.
    assert main(["upgrade", "--root", str(project), "--platform", platform.value, "--json"]) == 0
    upgrade_result = json.loads(capsys.readouterr().out)
    assert upgrade_result["ok"] is True

    # 3. Incremental uninstall: remove commit first while other retired tools remain installed.
    assert "commit" in retired_for_platform
    assert main([
        "uninstall", "commit", "--root", str(project), "--platform", platform.value, "--json",
    ]) == 0
    commit_uninstall = json.loads(capsys.readouterr().out)
    assert commit_uninstall["ok"] is True
    assert any(
        change == {"action": "remove", "package": "commit", "reason": ""}
        for change in commit_uninstall["results"][0]["changes"]
    )

    # 4. Uninstall all remaining retired tools via the public CLI.
    remaining_retired = [name for name in retired_for_platform if name != "commit"]
    assert main([
        "uninstall",
        *remaining_retired,
        "--root",
        str(project),
        "--platform",
        platform.value,
        "--json",
    ]) == 0
    uninstall_result = json.loads(capsys.readouterr().out)
    assert uninstall_result["ok"] is True
    removed_names = {
        change["package"]
        for change in uninstall_result["results"][0]["changes"]
        if change["action"] == "remove"
    }
    assert set(remaining_retired) <= removed_names
    assert "path-guard-common" in removed_names
    if platform is Platform.PI:
        assert "pi-path-guards" in removed_names
        assert "pi-transport" not in removed_names

    # Verify receipts contain only retained tools (plus pi-transport on Pi).
    store = ReceiptStore.load(state / "receipts.json")
    packages = store.installation(project, platform.value)["packages"]
    expected_remaining = set(RETAINED_TOOLS) | ({"pi-transport"} if platform is Platform.PI else set())
    assert set(packages) == expected_remaining

    # Verify user policy edits survived uninstall.
    assert retired_policy.read_text(encoding="utf-8") == edited_retired_policy
    assert retained_policy.read_text(encoding="utf-8") == edited_retained_policy

    # Verify provider-specific files, fragments, extensions, and host actions are cleanly removed,
    # while unrelated user settings and retained tools survive intact.
    if platform is Platform.CLAUDE:
        settings = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))
        assert settings["env"] == {"PERSONAL_FLAG": "keep"}
        commands = [
            (hook.get("command"), tuple(hook.get("args", [])))
            for groups in settings.get("hooks", {}).values()
            for group in groups
            for hook in group.get("hooks", [])
        ]
        assert ("/user/personal-hook.sh", ()) in commands
        rendered = json.dumps(settings)
        for token in (
            "commit_hook.py", "on_edit_block_hook.py", "on_edit_reminder_hook.py",
            "on_read_reminder_hook.py", "prefer_edit_tool_hook.py", "prefer_read_tool_hook.py",
        ):
            assert token not in rendered
            assert not (project / ".claude/hooks" / token).exists()
        assert not (project / ".claude/hooks/path_guard_common.py").exists()
        for skill in ("commit", "test-workflows", "report-gotchas"):
            assert not (project / ".claude/skills" / skill).exists()
        assert (project / ".claude/hooks/command_guard_hook.py").is_file()
        assert (project / ".claude/hooks/prefer_fewer_comments_hook.py").is_file()
        assert (project / ".claude/skills/caveman/SKILL.md").is_file()
    elif platform is Platform.CHATGPT:
        settings = json.loads((project / ".codex/hooks.json").read_text(encoding="utf-8"))
        rendered = json.dumps(settings)
        assert "/user/personal-codex-hook.sh" in rendered
        for token in (
            "commit_hook.py", "on_edit_block_hook.py", "on_edit_reminder_hook.py",
            "on_read_reminder_hook.py",
        ):
            assert token not in rendered
            assert not (project / ".codex/hooks" / token).exists()
        assert not (project / ".codex/hooks/path_guard_common.py").exists()
        for skill in ("commit", "test-workflows", "report-gotchas"):
            assert not (project / ".agents/skills" / skill).exists()
        assert (project / ".codex/hooks/command_guard_hook.py").is_file()
        assert (project / ".codex/hooks/prefer_fewer_comments_hook.py").is_file()
        assert (project / ".agents/skills/caveman/SKILL.md").is_file()
    else:
        settings = json.loads((project / ".pi/settings.json").read_text(encoding="utf-8"))
        assert settings["theme"] == "personal"
        assert "./personal" in settings["packages"]
        pi_root = project / ".pi"
        for retired_pkg in (
            "commit", "on-edit-block", "on-edit-reminder", "on-read-reminder",
            "pi-path-guards", "path-guard-common",
        ):
            assert not package_root(pi_root, retired_pkg).exists()
            assert f"harness-pi-{retired_pkg}" not in json.dumps(settings)
        for skill in ("test-workflows", "report-gotchas"):
            assert not (pi_root / "skills" / skill).exists()
        for kept_pkg in ("command-guard", "prefer-fewer-comments", "pi-transport"):
            assert package_root(pi_root, kept_pkg).is_dir()
        assert (pi_root / "skills/caveman/SKILL.md").is_file()


def test_remembered_missing_dependency_is_not_silently_reinstalled(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))

    assert main(["install", "caveman", "--root", str(project), "--platform", "claude", "--json"]) == 0
    capsys.readouterr()

    # Simulate an older receipt remembering a dependency that is no longer installed or active.
    receipts_path = state / "receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(receipts["installations"].values()))
    installation["packages"]["caveman"]["dependencies"] = ["test-workflows"]
    receipts_path.write_text(json.dumps(receipts), encoding="utf-8")

    assert main(["install", "tdd", "--root", str(project), "--platform", "claude", "--json"]) == 0
    install_result = json.loads(capsys.readouterr().out)
    assert install_result["ok"] is True
    assert not (project / ".claude/skills/test-workflows").exists()

    assert main(["upgrade", "--root", str(project), "--platform", "claude", "--json"]) == 0
    upgrade_result = json.loads(capsys.readouterr().out)
    assert upgrade_result["ok"] is True
    updated = json.loads(receipts_path.read_text(encoding="utf-8"))
    packages = next(iter(updated["installations"].values()))["packages"]
    assert set(packages) == {"caveman", "tdd"}
    assert packages["caveman"]["dependencies"] == []
