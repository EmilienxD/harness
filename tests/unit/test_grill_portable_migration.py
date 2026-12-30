"""Receipt-driven installation, upgrade, reinstall, and uninstall for portable grill-me-in-cloud."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from harness_cli.installer import CatalogueInstaller, Target, installed_packages
from harness_cli.manifest import discover
from harness_cli.pi_packages import package_root
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore

ROOT = Path(__file__).resolve().parents[2]
GRILL_PACKAGE = ROOT / "harness" / "planning" / "grill-me-in-cloud"
PROVEN_SKILL_SHA256 = "668f557dbcdd6540c1d2ec2fadbdd68802dbc80d2dbf4e62037c34ad86738f2d"
PROVEN_CLI_SHA256 = "66195a9525ab072a1695cfe0bb7b4260fdcefe6c98491d0e8aa9bd0d76540db5"


def _sha256(path: Path) -> str:
    # Normalize CRLF so git core.autocrlf=true on Windows matches canonical LF git blob hashes.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _build_legacy_baseline_catalogue(tmp_path: Path) -> dict:
    """Build a baseline 2.8.8 catalogue alongside current internal/peer packages."""
    legacy_root = tmp_path / "legacy-catalogue"
    shutil.copytree(ROOT / "harness" / "internal", legacy_root / "internal")
    shutil.copytree(ROOT / "harness" / "productivity" / "subagents", legacy_root / "productivity" / "subagents")
    shutil.copytree(ROOT / "harness" / "planning" / "prototype", legacy_root / "planning" / "prototype")
    shutil.copytree(ROOT / "harness" / "planning" / "websearch", legacy_root / "planning" / "websearch")
    shutil.copytree(ROOT / "harness" / "planning" / "grill-me", legacy_root / "planning" / "grill-me")
    shutil.copytree(ROOT / "harness" / "building" / "issue-readers", legacy_root / "building" / "issue-readers")

    pkg = legacy_root / "planning" / "grill-me-in-cloud"
    (pkg / "claude").mkdir(parents=True)
    (pkg / "chatgpt").mkdir(parents=True)
    (pkg / "pi").mkdir(parents=True)
    (pkg / "scripts").mkdir(parents=True)

    (pkg / "SKILL.md").write_text("---\nname: grill-me-in-cloud\ndescription: Legacy\n---\nLegacy.\n", encoding="utf-8")
    (pkg / "grill_me_in_cloud_hook.py").write_text("# legacy hook\n", encoding="utf-8")
    (pkg / "grill_cloud_pi.py").write_text("# legacy pi adapter\n", encoding="utf-8")
    (pkg / "pi" / "extension.ts").write_text("export default function() {}\n", encoding="utf-8")
    (pkg / "pi" / "relay.ts").write_text("export const relay = 1;\n", encoding="utf-8")
    (pkg / "scripts" / "download_grill_image.py").write_text("# legacy downloader\n", encoding="utf-8")
    (pkg / "chatgpt" / "openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n", encoding="utf-8")
    (pkg / "claude" / "settings.fragment.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "${PYTHON}",
                                    "args": ["${CLAUDE_DIR}/hooks/grill_me_in_cloud_hook.py", "--claude"],
                                }
                            ]
                        }
                    ],
                    "PostToolUse": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "${PYTHON}",
                                    "args": ["${CLAUDE_DIR}/hooks/grill_me_in_cloud_hook.py", "--claude"],
                                    "timeout": 120,
                                }
                            ]
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    (pkg / "chatgpt" / "hooks.fragment.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": '${PYTHON} "${HOOKS_DIR}/grill_me_in_cloud_hook.py" --chatgpt',
                                    "additionalContextLimit": 0,
                                }
                            ]
                        }
                    ],
                    "PostToolUse": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": '${PYTHON} "${HOOKS_DIR}/grill_me_in_cloud_hook.py" --chatgpt',
                                    "timeout": 120,
                                    "additionalContextLimit": 0,
                                }
                            ]
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    (pkg / "harness.toml").write_text(
        """name = "grill-me-in-cloud"
version = "2.8.8"
description = "Legacy grill package"
requires = []
dependencies = [{ name = "pi-transport", version = ">=1.0.0,<2.0.0", lifecycle = "coupled", platforms = ["pi"] }]
workspace_gitignore = [".harness/config.local.json"]

[platforms.claude]
status = "supported"
fragment = "claude/settings.fragment.json"

[platforms.chatgpt]
status = "supported"
fragment = "chatgpt/hooks.fragment.json"

[platforms.pi]
status = "supported"

[[files]]
src = "pi/extension.ts"
dest = ".harness-grill-me-in-cloud/index.ts"
root = "extensions"
platforms = ["pi"]

[[files]]
src = "grill_cloud_pi.py"
dest = "grill_cloud_pi.py"
root = "support"
platforms = ["pi"]

[[files]]
src = "pi/relay.ts"
dest = "grill-cloud/relay.ts"
root = "support"
platforms = ["pi"]

[[files]]
src = "SKILL.md"
dest = "grill-me-in-cloud/SKILL.md"
root = "skills"

[[files]]
src = "grill_me_in_cloud_hook.py"
dest = "grill_me_in_cloud_hook.py"
root = "hooks"
platforms = ["claude", "chatgpt"]

[[files]]
src = "grill_me_in_cloud_hook.py"
dest = "grill_me_in_cloud_hook.py"
root = "support"
platforms = ["pi"]

[[files]]
src = "chatgpt/openai.yaml"
dest = "grill-me-in-cloud/agents/openai.yaml"
root = "skills"
platforms = ["chatgpt"]

[[files]]
src = "scripts/download_grill_image.py"
dest = "grill-me-in-cloud/scripts/download_grill_image.py"
root = "skills"
""",
        encoding="utf-8",
    )
    return {name: replace(tool, actions=(), requires=()) for name, tool in discover(legacy_root).items()}


def test_shipped_portable_payload_matches_proven_hashes():
    skill = GRILL_PACKAGE / "SKILL.md"
    cli = GRILL_PACKAGE / "scripts" / "grill.py"
    assert skill.is_file()
    assert cli.is_file()
    assert not (GRILL_PACKAGE / "SKILL.portable.md").exists()
    assert not (GRILL_PACKAGE / "grill_me_in_cloud_hook.py").exists()
    assert not (GRILL_PACKAGE / "grill_cloud_pi.py").exists()
    assert not (GRILL_PACKAGE / "pi").exists()
    assert not (GRILL_PACKAGE / "claude").exists()
    assert not (GRILL_PACKAGE / "scripts" / "download_grill_image.py").exists()
    assert _sha256(skill) == PROVEN_SKILL_SHA256
    assert _sha256(cli) == PROVEN_CLI_SHA256


@pytest.mark.parametrize("platform", (Platform.CLAUDE, Platform.CHATGPT, Platform.PI, Platform.ANTIGRAVITY))
@pytest.mark.parametrize("scope", ("project", "user"))
def test_clean_install_reinstall_and_uninstall_across_platforms(platform, scope, tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_user(platform) if scope == "user" else Target.for_project(project, platform)
    store = ReceiptStore.load(tmp_path / "receipts.json")
    available = discover()
    installer = CatalogueInstaller(available, target, store)

    changes = installer.reconcile({"grill-me-in-cloud"})
    assert any(change.action == "install" and change.package == "grill-me-in-cloud" for change in changes)
    assert set(installed_packages(target, store)) == {"grill-me-in-cloud"}

    skill = target.destination_path("skills", "grill-me-in-cloud/SKILL.md")
    cli = target.destination_path("skills", "grill-me-in-cloud/scripts/grill.py")
    assert _sha256(skill) == PROVEN_SKILL_SHA256
    assert _sha256(cli) == PROVEN_CLI_SHA256

    # Portable script executes directly from its installed location without missing imports.
    probe = subprocess.run([sys.executable, str(cli), "--help"], capture_output=True, text=True, check=False)
    assert probe.returncode == 0
    for command in ("start", "publish", "wait", "list", "history"):
        assert command in probe.stdout

    # Codex/Antigravity target installs directly under .agents/skills with zero Codex hooks.
    if platform is Platform.CHATGPT:
        assert skill == (target.scope_root / ".agents" / "skills" / "grill-me-in-cloud" / "SKILL.md")
        assert (target.scope_root / ".agents" / "skills" / "grill-me-in-cloud" / "agents" / "openai.yaml").is_file()
        assert not (target.scope_root / ".codex").exists()
    elif platform is Platform.CLAUDE:
        assert not (target.install_root / "hooks").exists()
        assert not (target.install_root / "settings.json").exists()
    elif platform is Platform.PI:
        assert not (target.install_root / "extensions").exists()
        assert not (target.install_root / "npm").exists()
        assert not (target.install_root / "settings.json").exists()
    elif platform is Platform.ANTIGRAVITY:
        assert not (skill.parent / "agents" / "openai.yaml").exists()
        assert not (target.install_root / "hooks").exists()
        assert not (target.install_root / "hooks.json").exists()

    # Reinstall is a clean no-op.
    assert installer.reconcile({"grill-me-in-cloud"}) == []

    # Uninstall removes every owned file.
    reloaded = ReceiptStore.load(store.path)
    CatalogueInstaller(available, target, reloaded).reconcile(set())
    assert not installed_packages(target, reloaded)
    assert not skill.exists()
    assert not cli.exists()


@pytest.mark.parametrize("platform", (Platform.CLAUDE, Platform.CHATGPT, Platform.PI))
@pytest.mark.parametrize("scope", ("project", "user"))
def test_receipt_driven_upgrade_from_baseline_retires_relays_and_preserves_user_state(
    platform, scope, tmp_path, monkeypatch
):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_user(platform) if scope == "user" else Target.for_project(project, platform)
    store = ReceiptStore.load(tmp_path / "receipts.json")

    # Seed unrelated user config/hooks and recoverable staged legacy grill work.
    target.settings_path.parent.mkdir(parents=True, exist_ok=True)
    if platform is Platform.PI:
        unrelated_settings = {"theme": "personal-theme", "packages": ["npm:unrelated-user-package"]}
    else:
        unrelated_settings = {
            "hooks": {
                "UserPromptSubmit": [
                    {"hooks": [{"type": "command", "command": "echo unrelated-user-hook"}]}
                ]
            }
        }
    target.settings_path.write_text(json.dumps(unrelated_settings, indent=2) + "\n", encoding="utf-8")

    private_cfg = project / ".harness" / "config.local.json"
    private_cfg.parent.mkdir(parents=True, exist_ok=True)
    private_cfg.write_text(json.dumps({"version": 1, "grill": {"code": "1234"}}), encoding="utf-8")

    staged_draft = tmp_path / "state" / "grill" / "inboxes" / "abc123" / "round-001.json"
    staged_draft.parent.mkdir(parents=True, exist_ok=True)
    staged_draft.write_text('{"questions": []}', encoding="utf-8")

    staged_outbox = tmp_path / "state" / "grill" / "outbox" / "sessionhash" / "pub-1" / "publication.json"
    staged_outbox.parent.mkdir(parents=True, exist_ok=True)
    staged_outbox.write_text('{"payload": {"questions": []}}', encoding="utf-8")

    legacy = _build_legacy_baseline_catalogue(tmp_path)
    CatalogueInstaller(legacy, target, store).reconcile({"grill-me-in-cloud"})

    if platform in {Platform.CLAUDE, Platform.CHATGPT}:
        assert (target.destination_path("hooks", "grill_me_in_cloud_hook.py")).is_file()
        assert "grill_me_in_cloud_hook.py" in target.settings_path.read_text(encoding="utf-8")
    else:
        assert "pi-transport" in installed_packages(target, store)
        assert package_root(target.install_root, "grill-me-in-cloud").is_dir()

    # Upgrade to the shipped 3.0.0 portable catalogue.
    current = {name: replace(tool, actions=(), requires=()) for name, tool in discover().items()}
    reloaded = ReceiptStore.load(store.path)
    changes = CatalogueInstaller(current, target, reloaded).reconcile({"grill-me-in-cloud"})
    assert any(change.action == "upgrade" and change.package == "grill-me-in-cloud" for change in changes)

    packages = installed_packages(target, reloaded)
    assert set(packages) == {"grill-me-in-cloud"}
    assert packages["grill-me-in-cloud"]["version"] == "3.1.0"

    # Stale hooks, legacy downloader, Pi extension, and unused pi-transport are gone.
    assert not target.destination_path("skills", "grill-me-in-cloud/scripts/download_grill_image.py").exists()
    assert _sha256(target.destination_path("skills", "grill-me-in-cloud/SKILL.md")) == PROVEN_SKILL_SHA256
    assert _sha256(target.destination_path("skills", "grill-me-in-cloud/scripts/grill.py")) == PROVEN_CLI_SHA256

    settings_after = json.loads(target.settings_path.read_text(encoding="utf-8"))
    assert "grill_me_in_cloud_hook.py" not in json.dumps(settings_after)
    assert "harness-pi-grill-me-in-cloud" not in json.dumps(settings_after)
    assert "harness-pi-pi-transport" not in json.dumps(settings_after)

    if platform in {Platform.CLAUDE, Platform.CHATGPT}:
        assert not target.destination_path("hooks", "grill_me_in_cloud_hook.py").exists()
        assert settings_after["hooks"]["UserPromptSubmit"] == unrelated_settings["hooks"]["UserPromptSubmit"]
    else:
        assert not package_root(target.install_root, "grill-me-in-cloud").exists()
        assert not package_root(target.install_root, "pi-transport").exists()
        assert settings_after["theme"] == "personal-theme"
        assert settings_after["packages"] == ["npm:unrelated-user-package"]

    # Private configuration and recoverable pre-upgrade staged work survive untouched.
    assert json.loads(private_cfg.read_text(encoding="utf-8")) == {"version": 1, "grill": {"code": "1234"}}
    assert staged_draft.read_text(encoding="utf-8") == '{"questions": []}'
    assert staged_outbox.read_text(encoding="utf-8") == '{"payload": {"questions": []}}'


def test_pi_upgrade_preserves_pi_transport_when_subagents_still_requires_it(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    project = tmp_path / "project"
    project.mkdir()
    target = Target.for_project(project, Platform.PI)
    store = ReceiptStore.load(tmp_path / "receipts.json")

    legacy = _build_legacy_baseline_catalogue(tmp_path)
    CatalogueInstaller(legacy, target, store).reconcile({"grill-me-in-cloud", "subagents"})
    assert {"grill-me-in-cloud", "subagents", "pi-transport"} <= set(installed_packages(target, store))

    current = {name: replace(tool, actions=(), requires=()) for name, tool in discover().items()}
    reloaded = ReceiptStore.load(store.path)
    installer = CatalogueInstaller(current, target, reloaded)
    installer.reconcile({"grill-me-in-cloud", "subagents"})

    packages = installed_packages(target, reloaded)
    assert "grill-me-in-cloud" in packages
    assert packages["grill-me-in-cloud"]["version"] == "3.1.0"
    assert "subagents" in packages
    assert "pi-transport" in packages
    assert not package_root(target.install_root, "grill-me-in-cloud").exists()
    assert (package_root(target.install_root, "subagents") / "harness" / "pi-transport" / "transport.ts").is_file()
    assert (package_root(target.install_root, "pi-transport") / "harness" / "pi-transport" / "transport.ts").is_file()

    # Uninstalling grill-me-in-cloud still preserves subagents and pi-transport.
    installer.reconcile({"subagents"})
    remaining = installed_packages(target, reloaded)
    assert "grill-me-in-cloud" not in remaining
    assert "subagents" in remaining
    assert "pi-transport" in remaining
    assert (package_root(target.install_root, "pi-transport") / "harness" / "pi-transport" / "transport.ts").is_file()
