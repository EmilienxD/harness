import json
import subprocess

import pytest

from harness_cli.cli import main
from harness_cli.host_actions import PreparedAction


@pytest.fixture
def caveman_version():
    from harness_cli.manifest import discover

    return discover()["caveman"].version


def test_symlink_install_warns_about_git_worktree_checkout(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main([
        "install", "caveman", "--root", str(tmp_path), "--platform", "claude",
        "--skill-mode", "symlink", "--dry-run", "--json",
    ]) == 0

    output = capsys.readouterr()
    assert json.loads(output.out)["ok"] is True
    assert "Git worktrees" in output.err
    assert "core.symlinks" in output.err


def test_install_and_uninstall_preserve_unrelated_installed_versions(tmp_path, monkeypatch, capsys):
    from dataclasses import replace
    from harness_cli.manifest import discover

    available = discover()
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda: available)
    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0
    capsys.readouterr()
    available["caveman"] = replace(available["caveman"], version="99.0.0")

    for arguments in (["install", "tdd"], ["uninstall", "tdd"]):
        assert main([*arguments, "--platform", "claude", "--json"]) == 0
        result = json.loads(capsys.readouterr().out)
        assert all(change["package"] != "caveman" for change in result["results"][0]["changes"])


def test_interactive_root_is_passed_to_menu(tmp_path, monkeypatch):
    received = {}

    def menu(**kwargs):
        received.update(kwargs)
        return 0

    monkeypatch.setattr("harness_cli.cli.catalogue_menu", menu)
    assert main(["--root", str(tmp_path)]) == 0
    assert received["root"] == tmp_path


def test_global_root_is_used_by_install(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main([
        "--root", str(tmp_path), "install", "caveman", "--platform", "claude", "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["root"] == str(tmp_path.resolve())


def test_local_install_uses_checkout_runtime(tmp_path, monkeypatch, capsys):
    import subprocess
    from pathlib import Path

    checkout = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("harness_cli.host_actions.subprocess.run", run)
    monkeypatch.setattr("harness_cli.host_actions.shutil.which", lambda name: name)
    assert main([
        "--local", str(checkout), "install", "agent-launcher",
        "--root", str(tmp_path), "--platform", "claude", "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    install = next(command for command in commands if command[1:3] == ["tool", "install"])
    assert install[install.index("--from") + 1] == str(
        checkout / "harness/productivity/agent-launcher/runtime"
    )
    assert "--no-cache" in install


def test_install_is_non_interactive_and_emits_one_json_result(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert captured.err == ""
    assert result == {
        "schemaVersion": 1,
        "command": "install",
        "ok": True,
        "scope": "project",
        "root": str(tmp_path.resolve()),
        "platforms": ["claude"],
        "dryRun": False,
        "results": [
            {
                "platform": "claude",
                "product": "Claude Code",
                "status": "changed",
                "changes": [
                    {"action": "install", "package": "caveman", "reason": "selected"}
                ],
                "skipped": [],
            }
        ],
        "summary": {
            "targets": 1,
            "changedTargets": 1,
            "unchangedTargets": 0,
            "failedTargets": 0,
            "changes": 1,
            "skipped": 0,
        },
    }
    assert (tmp_path / ".claude/skills/caveman/SKILL.md").is_file()


def test_symlink_mode_shares_skill_directories_between_providers(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main([
        "install", "caveman", "--root", str(tmp_path), "--skill-mode", "symlink", "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    canonical = tmp_path / ".agents/skills/caveman"
    claude = tmp_path / ".claude/skills/caveman"
    assert (canonical / "SKILL.md").is_file()
    assert (canonical / "agents/openai.yaml").is_file()
    assert claude.is_symlink()
    assert claude.resolve() == canonical.resolve()

    assert main(["uninstall", "caveman", "--root", str(tmp_path), "--json"]) == 0
    capsys.readouterr()
    assert not claude.exists() and not claude.is_symlink()
    assert not canonical.exists()


@pytest.mark.parametrize("mode", [[], ["--skill-mode", "symlink"]])
def test_install_in_git_worktree_preserves_inherited_skill_links(
    tmp_path, monkeypatch, capsys, mode,
):
    from harness_cli.receipts import ReceiptStore

    source = tmp_path / "source"
    worktree = tmp_path / "worktree"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    subprocess.run(["git", "-C", str(source), "config", "core.symlinks", "true"], check=True)
    assert main([
        "install", "caveman", "--root", str(source), "--skill-mode", "symlink", "--json",
    ]) == 0
    capsys.readouterr()
    subprocess.run(["git", "-C", str(source), "add", "."], check=True)
    subprocess.run([
        "git", "-C", str(source), "-c", "user.name=Test", "-c", "user.email=test@example.com",
        "commit", "-qm", "Installed skills",
    ], check=True)
    subprocess.run([
        "git", "-C", str(source), "worktree", "add", "-q", "--detach", str(worktree),
    ], check=True)
    link = worktree / ".claude/skills/caveman"
    assert link.is_symlink()
    target = worktree / ".agents/skills/caveman"
    before = (target / "SKILL.md").read_bytes()
    args = ["install", "caveman", "--root", str(worktree), "--json", *mode]

    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert link.resolve() == target.resolve()
    assert (target / "SKILL.md").read_bytes() == before
    receipt = ReceiptStore.load().installation(worktree, "claude")["packages"]["caveman"]
    assert receipt["skillMode"] == "symlink"
    assert receipt["links"][0]["owned"] is False

    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["changes"] == 0
    assert main(["uninstall", "caveman", "--root", str(worktree), "--json"]) == 0
    capsys.readouterr()
    assert link.is_symlink()
    assert (target / "SKILL.md").read_bytes() == before
    assert (source / ".claude/skills/caveman").is_symlink()


@pytest.mark.parametrize("mode", [[], ["--skill-mode", "symlink"]])
@pytest.mark.parametrize("unsafe", ["unrelated", "parent", "target", "modified"])
def test_inherited_skill_link_safety(tmp_path, monkeypatch, capsys, unsafe, mode):
    import shutil
    from pathlib import Path

    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    root = tmp_path / "project"
    canonical = root / ".agents/skills/caveman"
    canonical.mkdir(parents=True)
    payload = Path(__file__).resolve().parents[2] / "harness/productivity/caveman/SKILL.md"
    shutil.copyfile(payload, canonical / "SKILL.md")
    link = root / ".claude/skills/caveman"
    link.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("outside", encoding="utf-8")
    if unsafe == "unrelated":
        link.symlink_to(outside, target_is_directory=True)
    elif unsafe == "parent":
        link.parent.rmdir()
        link.parent.symlink_to(outside, target_is_directory=True)
        (outside / "caveman").symlink_to(canonical, target_is_directory=True)
    else:
        if unsafe == "target":
            shutil.rmtree(canonical)
            canonical.symlink_to(outside, target_is_directory=True)
        else:
            (canonical / "SKILL.md").write_text("local changes", encoding="utf-8")
        link.symlink_to(canonical, target_is_directory=True)

    before = (link / "SKILL.md").read_bytes()
    assert main([
        "install", "caveman", "--root", str(root), "--platform", "claude", "--json", *mode,
    ]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert (link / "SKILL.md").read_bytes() == before
    assert (outside / "SKILL.md").read_text(encoding="utf-8") == "outside"
    assert not (tmp_path / "state/receipts.json").exists()


def test_inherited_skill_link_survives_upgrade_and_rejects_copy_conversion(
    tmp_path, monkeypatch, capsys,
):
    import shutil
    from dataclasses import replace
    from harness_cli.manifest import discover
    from harness_cli.receipts import ReceiptStore

    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    available = discover()
    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda: available)
    canonical = tmp_path / ".agents/skills/caveman"
    canonical.mkdir(parents=True)
    for payload in available["caveman"].expand("claude"):
        if payload.root == "skills":
            destination = tmp_path / ".agents/skills" / payload.dest
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(payload.source, destination)
    link = tmp_path / ".claude/skills/caveman"
    link.parent.mkdir(parents=True)
    link.symlink_to(canonical, target_is_directory=True)
    args = ["install", "caveman", "--root", str(tmp_path), "--platform", "claude", "--json"]
    assert main(args) == 0
    capsys.readouterr()
    available["caveman"] = replace(available["caveman"], version="99.0.0")
    assert main(args) == 0
    capsys.readouterr()
    receipt = ReceiptStore.load().installation(tmp_path, "claude")["packages"]["caveman"]
    assert receipt["version"] == "99.0.0"
    assert receipt["links"][0]["owned"] is False
    before = (tmp_path / "state/receipts.json").read_bytes()
    assert main([*args, "--skill-mode", "copy"]) == 1
    assert "unowned skill symlink" in json.loads(capsys.readouterr().out)["results"][0]["error"]
    assert link.is_symlink()
    assert (tmp_path / "state/receipts.json").read_bytes() == before


def test_skill_mode_can_switch_between_copy_and_symlink(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    args = ["install", "caveman", "--root", str(tmp_path), "--platform", "claude", "--json"]
    claude = tmp_path / ".claude/skills/caveman"
    canonical = tmp_path / ".agents/skills/caveman"

    assert main(args) == 0
    capsys.readouterr()
    assert claude.is_dir() and not claude.is_symlink()

    assert main([*args, "--skill-mode", "symlink"]) == 0
    capsys.readouterr()
    assert claude.is_symlink()
    assert (canonical / "SKILL.md").is_file()

    assert main([*args, "--skill-mode", "copy"]) == 0
    capsys.readouterr()
    assert claude.is_dir() and not claude.is_symlink()
    assert (claude / "SKILL.md").is_file()
    assert not canonical.exists()


def test_symlink_mode_preserves_shared_skill_when_only_one_provider_is_removed(
    tmp_path, monkeypatch, capsys,
):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main([
        "install", "caveman", "--root", str(tmp_path), "--skill-mode", "symlink", "--json",
    ]) == 0
    capsys.readouterr()

    assert main([
        "uninstall", "caveman", "--root", str(tmp_path), "--platform", "chatgpt", "--json",
    ]) == 0
    capsys.readouterr()
    assert (tmp_path / ".claude/skills/caveman").is_symlink()
    assert (tmp_path / ".agents/skills/caveman/SKILL.md").is_file()
    assert not (tmp_path / ".agents/skills/caveman/agents/openai.yaml").exists()

    assert main([
        "uninstall", "caveman", "--root", str(tmp_path), "--platform", "claude", "--json",
    ]) == 0
    capsys.readouterr()
    assert not (tmp_path / ".agents/skills/caveman").exists()
    assert not (tmp_path / ".claude/skills/caveman").is_symlink()


def test_symlink_mode_links_every_skill_in_a_multi_skill_package(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main([
        "install", "todo-hitl", "--root", str(tmp_path), "--skill-mode", "symlink", "--json",
    ]) == 0
    capsys.readouterr()

    for name in ("mark-as-todo-hitl", "address-todo-hitl"):
        canonical = tmp_path / ".agents/skills" / name
        claude = tmp_path / ".claude/skills" / name
        assert (canonical / "SKILL.md").is_file()
        assert (canonical / "agents/openai.yaml").is_file()
        assert claude.is_symlink()
        assert claude.resolve() == canonical.resolve()


def test_symlink_install_rolls_back_files_and_links_on_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    def fail_settings(path, value):
        raise OSError("settings failed")

    monkeypatch.setattr("harness_cli.installer._write_json", fail_settings)
    assert main([
        "install", "enable-desktop-notification", "--root", str(tmp_path), "--platform", "claude",
        "--skill-mode", "symlink", "--json",
    ]) == 1
    assert "settings failed" in json.loads(capsys.readouterr().out)["results"][0]["error"]
    assert not (tmp_path / ".claude/skills/enable-desktop-notification").is_symlink()
    assert not (tmp_path / ".agents/skills/enable-desktop-notification/SKILL.md").exists()
    assert not (tmp_path / "state/receipts.json").exists()


def test_failed_switch_from_symlink_to_copy_restores_original_layout(
    tmp_path, monkeypatch, capsys,
):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    args = ["install", "enable-desktop-notification", "--root", str(tmp_path), "--platform", "claude", "--json"]
    assert main([*args, "--skill-mode", "symlink"]) == 0
    capsys.readouterr()
    before = (tmp_path / "state/receipts.json").read_bytes()

    def fail_settings(path, value):
        raise OSError("settings failed")

    monkeypatch.setattr("harness_cli.installer._write_json", fail_settings)
    assert main([*args, "--skill-mode", "copy"]) == 1
    capsys.readouterr()

    assert (tmp_path / ".claude/skills/enable-desktop-notification").is_symlink()
    assert (tmp_path / ".agents/skills/enable-desktop-notification/SKILL.md").is_file()
    assert (tmp_path / "state/receipts.json").read_bytes() == before


def test_list_json_reports_installed_catalogue_packages(
    tmp_path, monkeypatch, capsys, caveman_version
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0
    capsys.readouterr()

    assert main(["list", "--installed", "--platform", "claude", "--json"]) == 0

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert captured.err == ""
    assert result["schemaVersion"] == 1
    assert result["command"] == "list"
    assert result["ok"] is True
    assert result["scope"] == "project"
    assert result["platforms"] == ["claude"]
    assert result["packages"] == [
        {
            "name": "caveman",
            "available": True,
            "version": caveman_version,
            "description": "Ultra-compressed communication mode (~75% fewer tokens)",
            "category": "productivity",
            "docs": "https://github.com/EmilienxD/harness/blob/main/harness/productivity/caveman/SKILL.md",
            "support": {"claude": {"status": "supported"}},
            "installed": [
                {"platform": "claude", "version": caveman_version, "ownership": "selected"}
            ],
        }
    ]


def test_list_installed_surfaces_packages_missing_from_the_pinned_catalogue(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    assert main([
        "install", "caveman", "stop-overthinking", "--platform", "claude", "--json"
    ]) == 0
    capsys.readouterr()
    receipts_path = state / "receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(receipts["installations"].values()))
    retired_package = installation["packages"].pop("caveman")
    installation["packages"]["retired-caveman"] = retired_package
    receipts_path.write_text(json.dumps(receipts), encoding="utf-8")

    assert main(["list", "--installed", "--platform", "claude", "--json"]) == 0

    result = json.loads(capsys.readouterr().out)
    assert [package["name"] for package in result["packages"]] == [
        "stop-overthinking",
        "retired-caveman",
    ]
    assert result["packages"][0]["available"] is True
    assert result["packages"][1] == {
        "name": "retired-caveman",
        "available": False,
        "installed": [
            {"platform": "claude", "version": retired_package["version"], "ownership": "selected"}
        ],
    }


def test_info_json_exposes_dependency_and_platform_contract(capsys):
    assert main(["info", "subagents", "--json"]) == 0

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert captured.err == ""
    assert result["schemaVersion"] == 1
    assert result["command"] == "info"
    assert result["ok"] is True
    package = result["packages"][0]
    assert package["name"] == "subagents"
    assert package["category"] == "productivity"
    assert package["platforms"] == {
        "claude": {"status": "supported"},
        "chatgpt": {"status": "supported"},
        "pi": {"status": "supported"},
        "antigravity": {"status": "supported"},
        "grok": {"status": "supported"},
    }
    assert package["dependencies"] == []
    assert package["actions"] == ["uv-tool"]


def test_uninstall_removes_only_named_explicit_packages(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main(
        ["install", "caveman", "stop-overthinking", "--platform", "claude", "--json"]
    ) == 0
    capsys.readouterr()

    assert main(["uninstall", "caveman", "--platform", "claude", "--json"]) == 0

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert captured.err == ""
    assert result["command"] == "uninstall"
    assert result["results"][0]["changes"] == [
        {"action": "remove", "package": "caveman", "reason": ""}
    ]
    assert not (tmp_path / ".claude/skills/caveman/SKILL.md").exists()
    assert (tmp_path / ".claude/skills/stop-overthinking/SKILL.md").is_file()


def test_retained_package_survives_upgrade_and_can_be_uninstalled(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0
    capsys.readouterr()
    receipts_path = state / "receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(receipts["installations"].values()))
    installation["packages"]["caveman"]["ownership"] = "retained"
    receipts_path.write_text(json.dumps(receipts), encoding="utf-8")

    assert main(["upgrade", "--platform", "claude", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["changes"] == 0
    assert main(["uninstall", "caveman", "--platform", "claude", "--json"]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["results"][0]["changes"] == [
        {"action": "remove", "package": "caveman", "reason": ""}
    ]


def test_upgrade_reconciles_existing_selection_to_current_catalogue(
    tmp_path, monkeypatch, capsys, caveman_version
):
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0
    capsys.readouterr()
    receipts_path = state / "receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(receipts["installations"].values()))
    installation["packages"]["caveman"]["version"] = "0.9.0"
    receipts_path.write_text(json.dumps(receipts), encoding="utf-8")

    assert main(["upgrade", "--platform", "claude", "--json"]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["command"] == "upgrade"
    assert result["results"][0]["changes"] == [
        {"action": "upgrade", "package": "caveman", "reason": f"0.9.0 -> {caveman_version}"}
    ]
    updated = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(updated["installations"].values()))
    assert installation["packages"]["caveman"]["version"] == caveman_version


def test_json_operational_errors_keep_stdout_machine_readable(capsys):
    assert main(["install", "not-a-package", "--json"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schemaVersion": 1,
        "command": "install",
        "ok": False,
        "error": {
            "type": "operation",
            "message": "unknown catalogue package(s): not-a-package",
        },
    }


def test_uninstall_rejects_an_unknown_package_that_is_not_installed(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main(["uninstall", "not-a-package", "--json"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schemaVersion": 1,
        "command": "uninstall",
        "ok": False,
        "error": {
            "type": "operation",
            "message": "unknown catalogue package(s): not-a-package",
        },
    }


def test_json_usage_errors_are_distinct_and_do_no_work(capsys):
    assert main(["uninstall", "--json"]) == 2

    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schemaVersion": 1,
        "command": "uninstall",
        "ok": False,
        "error": {
            "type": "usage",
            "message": "specify package names or use --all",
        },
    }


def test_argparse_errors_are_json_when_requested(capsys):
    assert main(["install", "caveman", "--platform", "unknown-agent", "--json"]) == 2

    captured = capsys.readouterr()
    assert captured.err == ""
    result = json.loads(captured.out)
    assert result["command"] == "install"
    assert result["ok"] is False
    assert result["error"]["type"] == "usage"
    assert "invalid choice" in result["error"]["message"]


def test_cursor_platform_alias_resolves_to_grok_and_deduplicates(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main(["list", "--root", str(tmp_path), "--platform", "cursor", "--json"]) == 0
    single = json.loads(capsys.readouterr().out)
    assert single["ok"] is True
    assert single["platforms"] == ["grok"]

    assert main([
        "list", "--root", str(tmp_path), "--platform", "grok", "--platform", "cursor", "--json",
    ]) == 0
    deduped = json.loads(capsys.readouterr().out)
    assert deduped["ok"] is True
    assert deduped["platforms"] == ["grok"]


def test_install_dry_run_reports_plan_without_writing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))

    assert main(
        ["install", "caveman", "--platform", "claude", "--dry-run", "--json"]
    ) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["dryRun"] is True
    assert result["results"][0]["changes"] == [
        {"action": "install", "package": "caveman", "reason": "selected"}
    ]
    assert not (tmp_path / ".claude").exists()
    assert not state.exists()


def test_project_root_must_be_an_existing_directory_even_for_dry_run(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    missing = tmp_path / "mistyped-project"

    assert main([
        "install", "caveman", "--root", str(missing), "--dry-run", "--json"
    ]) == 2

    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schemaVersion": 1,
        "command": "install",
        "ok": False,
        "error": {
            "type": "usage",
            "message": f"project root is not an existing directory: {missing}",
        },
    }
    assert not missing.exists()
    assert not (tmp_path / "state").exists()


def test_install_all_is_explicit_and_cannot_be_combined_with_names(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))

    assert main(["install", "--all", "--platform", "claude", "--dry-run", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    installed = {
        change["package"]
        for change in result["results"][0]["changes"]
        if change["reason"] == "selected"
    }
    catalogue = json.loads(_run_json(capsys, ["list", "--json"]))["packages"]
    assert installed == {
        package["name"]
        for package in catalogue
        if package["support"]["claude"]["status"] == "supported"
    }

    assert main(["install", "caveman", "--all", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["type"] == "usage"


def _run_json(capsys, arguments):
    assert main(arguments) == 0
    return capsys.readouterr().out


def test_target_failures_are_structured_and_return_one(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    assert main(["install", "caveman", "--platform", "claude", "--json"]) == 0
    capsys.readouterr()
    installed = tmp_path / ".claude/skills/caveman/SKILL.md"
    installed.write_text("user change", encoding="utf-8")
    receipts_path = state / "receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8"))
    installation = next(iter(receipts["installations"].values()))
    installation["packages"]["caveman"]["version"] = "0.9.0"
    receipts_path.write_text(json.dumps(receipts), encoding="utf-8")

    assert main(["upgrade", "--platform", "claude", "--json"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    result = json.loads(captured.out)
    assert result["ok"] is False
    assert result["summary"] == {
        "targets": 1,
        "changedTargets": 0,
        "unchangedTargets": 0,
        "failedTargets": 1,
        "changes": 1,
        "skipped": 0,
    }
    assert result["results"][0]["status"] == "failed"
    assert "installed file was modified" in result["results"][0]["error"]


def test_multi_platform_failure_leaves_every_target_unchanged(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    conflicting = tmp_path / ".agents" / "skills" / "caveman" / "SKILL.md"
    conflicting.parent.mkdir(parents=True)
    conflicting.write_text("user-owned", encoding="utf-8")

    assert main(["install", "caveman", "--root", str(tmp_path), "--json"]) == 1

    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert [result["status"] for result in payload["results"]] == ["failed", "failed"]
    assert not (tmp_path / ".claude" / "skills" / "caveman" / "SKILL.md").exists()
    assert conflicting.read_text(encoding="utf-8") == "user-owned"
    assert not (state / "receipts.json").exists()


def test_overwrite_flag_replaces_files_harness_does_not_own(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    conflicting = tmp_path / ".claude" / "skills" / "caveman" / "SKILL.md"
    conflicting.parent.mkdir(parents=True)
    conflicting.write_text("user-owned", encoding="utf-8")
    arguments = ["install", "caveman", "--root", str(tmp_path), "--platform", "claude", "--json"]

    assert main(arguments) == 1

    error = json.loads(capsys.readouterr().out)["results"][0]["error"]
    assert "unowned file" in error
    assert "--overwrite" in error

    assert main([*arguments, "--overwrite"]) == 0

    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert conflicting.read_text(encoding="utf-8") != "user-owned"


def test_invalid_nested_receipt_is_reported_as_an_operation_error(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    state.mkdir()
    (state / "receipts.json").write_text(
        json.dumps({"version": 1, "installations": {"bad": {"packages": {"x": []}}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))

    assert main(["list", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["type"] == "operation"


def test_adopt_flag_takes_over_a_host_product_harness_does_not_own(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    applied = []
    monkeypatch.setattr("harness_cli.installer.host_action_is_installed", lambda action: True)
    monkeypatch.setattr(
        "harness_cli.installer.prepare_host_action",
        lambda action: PreparedAction(action),
    )
    monkeypatch.setattr(
        "harness_cli.installer.apply_host_action",
        lambda prepared: applied.append(prepared.action),
    )
    arguments = [
        "install", "agent-launcher", "--root", str(tmp_path), "--platform", "claude", "--json",
    ]

    assert main(arguments) == 1

    error = json.loads(capsys.readouterr().out)["results"][0]["error"]
    assert "uv tool harness-agent-launcher (agent-launcher)" in error
    assert "--adopt" in error
    assert applied == []

    assert main([*arguments, "--adopt"]) == 0

    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert [action.data["package"] for action in applied] == ["harness-agent-launcher"]
