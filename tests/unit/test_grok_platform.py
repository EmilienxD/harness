from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from harness_cli.installer import (
    CatalogueInstaller,
    InstallError,
    Target,
    _substitute,
    installed_packages,
    reconcile_targets,
)
from harness_cli.manifest import ManifestError, load_tool
from harness_cli.platforms import DEFAULT_PLATFORMS, Platform, get_adapter
from harness_cli.receipts import ReceiptStore


def _make_grok_hook_tool(
    root: Path,
    name: str,
    version: str,
    *,
    script_name: str | None = None,
    matcher: str = "Shell",
    tui_matcher: str = "Bash",
    body: str = "print('{}')\n",
):
    package_dir = root / f"{name}-{version}"
    (package_dir / "grok").mkdir(parents=True, exist_ok=True)
    hook_file = script_name or f"{name.replace('-', '_')}_hook.py"
    (package_dir / hook_file).write_text(body, encoding="utf-8")
    (package_dir / "SKILL.md").write_text(f"# {name} {version}\n", encoding="utf-8")
    (package_dir / "grok" / "hooks.fragment.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": tui_matcher,
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": f'${{PYTHON}} "${{HOOKS_DIR}}/{hook_file}" --grok',
                                }
                            ],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    (package_dir / "grok" / "cursor.hooks.fragment.json").write_text(
        json.dumps(
            {
                "version": 1,
                "hooks": {
                    "preToolUse": [
                        {
                            "matcher": matcher,
                            "command": f'${{PYTHON}} "${{HOOKS_DIR}}/{hook_file}" --grok',
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (package_dir / "harness.toml").write_text(
        f'name = "{name}"\n'
        f'version = "{version}"\n'
        'description = "Synthetic Grok Build hook tool"\n\n'
        '[platforms.grok]\n'
        'status = "supported"\n'
        'fragment = "grok/hooks.fragment.json"\n'
        'companion_fragment = "grok/cursor.hooks.fragment.json"\n\n'
        '[platforms.chatgpt]\n'
        'status = "supported"\n\n'
        '[[files]]\n'
        'src = "SKILL.md"\n'
        f'dest = "{name}/SKILL.md"\n'
        'root = "skills"\n\n'
        '[[files]]\n'
        f'src = "{hook_file}"\n'
        f'dest = "{hook_file}"\n'
        'root = "hooks"\n'
        'platforms = ["grok"]\n',
        encoding="utf-8",
    )
    return load_tool(package_dir)


def test_platform_parse_and_grok_adapter_roots(tmp_path, monkeypatch):
    assert Platform.parse("grok") is Platform.GROK
    assert Platform.parse("cursor") is Platform.GROK
    assert Platform.parse(Platform.GROK) is Platform.GROK
    assert DEFAULT_PLATFORMS == (Platform.CLAUDE, Platform.CHATGPT)

    adapter = get_adapter("cursor")
    assert adapter.platform is Platform.GROK
    assert adapter.product_name == "Grok Build"
    assert "/hooks-trust" in adapter.restart_guidance

    project = tmp_path / "project"
    project.mkdir()
    project_target = Target.for_project(project, Platform.GROK)
    assert project_target.install_root == project.resolve() / ".grok"
    assert project_target.destination_path("skills", "demo/SKILL.md") == (
        project.resolve() / ".agents/skills/demo/SKILL.md"
    )
    assert project_target.destination_path("hooks", "demo_hook.py") == (
        project.resolve() / ".grok/hooks/demo_hook.py"
    )
    assert project_target.settings_path == project.resolve() / ".grok/hooks/harness.json"
    assert project_target.companion_settings_path == project.resolve() / ".cursor/hooks.json"

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    user_target = Target.for_user(Platform.GROK)
    assert user_target.install_root == home.resolve() / ".grok"
    assert user_target.destination_path("skills", "demo/SKILL.md") == (
        home.resolve() / ".agents/skills/demo/SKILL.md"
    )
    assert user_target.settings_path == home.resolve() / ".grok/hooks/harness.json"
    assert user_target.companion_settings_path == home.resolve() / ".cursor/hooks.json"

    placeholders = adapter.placeholders(project.resolve(), False)
    assert placeholders["${HOOKS_DIR}"] == (project.resolve() / ".grok/hooks").as_posix()

    with pytest.raises(ValueError, match="--local is not supported for the Grok Build target"):
        adapter.config_path(project, False, True)


def test_windows_grok_python_substitution_uses_unquoted_posix_and_rejects_spaces(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows shell command")
    target = Target.for_project(tmp_path, Platform.GROK)
    substituted = _substitute(
        {"command": '${PYTHON} "${HOOKS_DIR}/hook.py" --grok'},
        target,
        (r"C:\Python313\python.exe", []),
    )
    assert substituted["command"] == (
        f'C:/Python313/python.exe "{(tmp_path.resolve() / ".grok/hooks").as_posix()}/hook.py" --grok'
    )
    with pytest.raises(InstallError, match="Grok Build hooks require a Python path without spaces"):
        _substitute(
            '${PYTHON} "${HOOKS_DIR}/hook.py" --grok',
            target,
            (r"C:\Program Files\Python 3.12\python.exe", []),
        )


def test_manifest_validates_missing_or_non_string_companion_fragment(tmp_path):
    missing_dir = tmp_path / "missing-companion"
    missing_dir.mkdir()
    (missing_dir / "SKILL.md").write_text("# x\n", encoding="utf-8")
    (missing_dir / "harness.toml").write_text(
        'name = "missing-companion"\nversion = "1.0.0"\ndescription = "x"\n'
        '[platforms.grok]\nstatus = "supported"\ncompanion_fragment = "grok/missing.json"\n'
        '[[files]]\nsrc = "SKILL.md"\ndest = "missing-companion/SKILL.md"\nroot = "skills"\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestError, match="companion_fragment"):
        load_tool(missing_dir)

    bad_type_dir = tmp_path / "bad-companion"
    bad_type_dir.mkdir()
    (bad_type_dir / "SKILL.md").write_text("# x\n", encoding="utf-8")
    (bad_type_dir / "harness.toml").write_text(
        'name = "bad-companion"\nversion = "1.0.0"\ndescription = "x"\n'
        '[platforms.grok]\nstatus = "supported"\ncompanion_fragment = 123\n'
        '[[files]]\nsrc = "SKILL.md"\ndest = "bad-companion/SKILL.md"\nroot = "skills"\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestError, match="companion_fragment must be a string"):
        load_tool(bad_type_dir)


@pytest.mark.parametrize("scope", ("project", "user"))
def test_grok_companion_config_install_upgrade_and_uninstall_lifecycle(
    tmp_path, monkeypatch, scope
):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    project = tmp_path / "project"
    project.mkdir()

    tool_v1 = _make_grok_hook_tool(tmp_path / "src", "guard-one", "1.0.0", matcher="Shell")
    tool_v2 = _make_grok_hook_tool(
        tmp_path / "src", "guard-one", "1.1.0", matcher="Shell|Write", body="print('{\"v\": 2}')\n"
    )
    store = ReceiptStore.load(tmp_path / "receipts.json")
    target = Target.for_user(Platform.GROK) if scope == "user" else Target.for_project(project, Platform.GROK)

    CatalogueInstaller({tool_v1.name: tool_v1}, target, store).reconcile({tool_v1.name})

    tui_config = target.read_settings()
    ade_config = target.read_companion_settings()
    tui_command = tui_config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    ade_entry = ade_config["hooks"]["preToolUse"][0]
    assert ade_config["version"] == 1
    assert ade_entry["matcher"] == "Shell"
    assert ade_entry["command"] == tui_command
    assert (target.scope_root / ".grok/hooks/guard_one_hook.py").as_posix() in tui_command

    receipt = installed_packages(target, store)[tool_v1.name]
    assert receipt["companion_fragment"]["version"] == 1
    assert len(receipt["companion_fragment"]["hooks"]["preToolUse"]) == 1

    CatalogueInstaller({tool_v2.name: tool_v2}, target, store).reconcile({tool_v2.name})
    upgraded_ade = target.read_companion_settings()
    assert upgraded_ade["version"] == 1
    assert [e["matcher"] for e in upgraded_ade["hooks"]["preToolUse"]] == ["Shell|Write"]

    CatalogueInstaller({tool_v2.name: tool_v2}, target, store).reconcile(set())
    assert not target.settings_path.exists()
    assert not target.companion_settings_path.exists()
    assert not (target.scope_root / ".cursor").exists()
    assert not (target.scope_root / ".grok").exists()


def test_grok_companion_config_preserves_peers_and_user_entries(tmp_path, monkeypatch):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_project(project, Platform.GROK)
    store = ReceiptStore.load(tmp_path / "receipts.json")

    first = _make_grok_hook_tool(tmp_path / "src", "first-guard", "1.0.0", matcher="Shell")
    second = _make_grok_hook_tool(tmp_path / "src", "second-guard", "1.0.0", matcher="Write")
    tools = {first.name: first, second.name: second}

    CatalogueInstaller(tools, target, store).reconcile({"first-guard", "second-guard"})
    ade = target.read_companion_settings()
    assert ade["version"] == 1
    assert len(ade["hooks"]["preToolUse"]) == 2

    CatalogueInstaller(tools, target, store).reconcile({"second-guard"})
    ade = target.read_companion_settings()
    assert ade["version"] == 1
    assert [e["matcher"] for e in ade["hooks"]["preToolUse"]] == ["Write"]

    ade["hooks"]["afterFileEdit"] = [{"command": "./format.sh"}]
    target.companion_settings_path.write_text(json.dumps(ade, indent=2), encoding="utf-8")

    CatalogueInstaller(tools, target, store).reconcile(set())
    assert not target.settings_path.exists()
    assert target.companion_settings_path.is_file()
    assert target.read_companion_settings() == {
        "version": 1,
        "hooks": {"afterFileEdit": [{"command": "./format.sh"}]},
    }


def test_grok_companion_config_cleanly_removes_last_peer_when_no_user_hooks_exist(
    tmp_path, monkeypatch
):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_project(project, Platform.GROK)
    store = ReceiptStore.load(tmp_path / "receipts.json")

    first = _make_grok_hook_tool(tmp_path / "src", "first-guard", "1.0.0", matcher="Shell")
    second = _make_grok_hook_tool(tmp_path / "src", "second-guard", "1.0.0", matcher="Write")
    tools = {first.name: first, second.name: second}

    CatalogueInstaller(tools, target, store).reconcile({"first-guard"})
    CatalogueInstaller(tools, target, store).reconcile({"first-guard", "second-guard"})
    CatalogueInstaller(tools, target, store).reconcile({"second-guard"})
    assert target.read_companion_settings()["version"] == 1

    CatalogueInstaller(tools, target, store).reconcile(set())
    assert not target.companion_settings_path.exists()
    assert not (project / ".cursor").exists()


def test_grok_companion_config_rolls_back_on_failure(tmp_path, monkeypatch):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_project(project, Platform.GROK)
    store = ReceiptStore.load(tmp_path / "receipts.json")
    tool = _make_grok_hook_tool(tmp_path / "src", "guard-rollback", "1.0.0")

    user_existing = {"version": 1, "hooks": {"afterFileEdit": [{"command": "./lint.sh"}]}}
    target.companion_settings_path.parent.mkdir(parents=True)
    target.companion_settings_path.write_text(json.dumps(user_existing), encoding="utf-8")

    real_write_json = __import__("harness_cli.installer", fromlist=["_write_json"])._write_json
    writes = []

    def fail_on_companion(path, value, style=None):
        writes.append(path)
        if path == target.companion_settings_path:
            raise OSError("companion write failed")
        return real_write_json(path, value, style)

    monkeypatch.setattr("harness_cli.installer._write_json", fail_on_companion)

    with pytest.raises(InstallError, match="companion write failed"):
        CatalogueInstaller({tool.name: tool}, target, store).reconcile({tool.name})

    assert writes == [target.settings_path, target.companion_settings_path]
    assert not target.settings_path.exists()
    assert not (project / ".grok").exists()
    assert target.read_companion_settings() == user_existing
    assert not installed_packages(target, store)


def test_grok_shares_agents_skills_cleanly_with_chatgpt(tmp_path, monkeypatch):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    project = tmp_path / "project"
    project.mkdir()
    store = ReceiptStore.load(tmp_path / "receipts.json")
    tool = _make_grok_hook_tool(tmp_path / "src", "shared-grok", "1.0.0")
    tools = {tool.name: tool}

    reconcile_targets([
        (CatalogueInstaller(tools, Target.for_project(project, Platform.CHATGPT), store), {tool.name}),
        (CatalogueInstaller(tools, Target.for_project(project, Platform.GROK), store), {tool.name}),
    ])
    skill_path = project / ".agents/skills/shared-grok/SKILL.md"
    assert skill_path.is_file()
    assert (project / ".grok/hooks/harness.json").is_file()
    assert (project / ".cursor/hooks.json").is_file()

    CatalogueInstaller(tools, Target.for_project(project, Platform.GROK), store).reconcile(set())
    assert skill_path.is_file()
    assert not (project / ".grok/hooks/harness.json").exists()
    assert not (project / ".cursor/hooks.json").exists()

    CatalogueInstaller(tools, Target.for_project(project, Platform.CHATGPT), store).reconcile(set())
    assert not skill_path.exists()
