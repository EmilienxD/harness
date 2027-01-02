from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from harness_cli.cli import main
from harness_cli.manifest import SupportStatus, discover
from harness_cli.platforms import Platform

ROOT = Path(__file__).resolve().parents[2]
AUDIT_DIR = ROOT / "harness/planning/audit"


def _parse_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if ":" in line and not line.startswith(" "):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


def test_audit_manifest_and_portable_skill_metadata():
    tool = discover()["audit"]
    assert tool.version == "2.1.1"
    assert tool.support_for(Platform.CLAUDE).status is SupportStatus.SUPPORTED
    assert tool.support_for(Platform.CHATGPT).status is SupportStatus.SUPPORTED
    assert tool.support_for(Platform.PI).status is SupportStatus.SUPPORTED
    assert tool.support_for(Platform.ANTIGRAVITY).status is SupportStatus.SUPPORTED
    assert tool.support_for(Platform.GROK).status is SupportStatus.SUPPORTED
    assert not tool.actions
    assert not tool.requires

    claude_files = [(f.root, f.dest) for f in tool.expand(Platform.CLAUDE, "project")]
    pi_files = [(f.root, f.dest) for f in tool.expand(Platform.PI, "project")]
    antigravity_files = [(f.root, f.dest) for f in tool.expand(Platform.ANTIGRAVITY, "project")]
    grok_files = [(f.root, f.dest) for f in tool.expand(Platform.GROK, "project")]
    chatgpt_files = [(f.root, f.dest) for f in tool.expand(Platform.CHATGPT, "project")]
    assert claude_files == [("skills", "audit/SKILL.md")]
    assert pi_files == [("skills", "audit/SKILL.md")]
    assert antigravity_files == [("skills", "audit/SKILL.md")]
    assert grok_files == [("skills", "audit/SKILL.md")]
    assert chatgpt_files == [
        ("skills", "audit/SKILL.md"),
        ("skills", "audit/agents/openai.yaml"),
    ]

    frontmatter = _parse_frontmatter(AUDIT_DIR / "SKILL.md")
    assert frontmatter["name"] == "audit"
    assert frontmatter["disable-model-invocation"] == "true"
    assert frontmatter["argument-hint"] == "[instructions]"

    openai_yaml = (AUDIT_DIR / "chatgpt/openai.yaml").read_text(encoding="utf-8")
    assert "allow_implicit_invocation: false" in openai_yaml


def _seed_unrelated_state(root: Path, pi_agent: Path, platform: Platform, scope: str) -> list[tuple[Path, str]]:
    preserved: list[tuple[Path, str]] = []
    if platform is Platform.CLAUDE:
        base = (root / ".claude") if scope == "project" else (root / "home/.claude")
        skill = base / "skills/personal/SKILL.md"
        settings = base / "settings.json"
        settings_body = json.dumps({"env": {"KEEP_ME": "1"}})
    elif platform is Platform.CHATGPT:
        skill_base = (root / ".agents") if scope == "project" else (root / "home/.agents")
        cfg_base = (root / ".codex") if scope == "project" else (root / "home/.codex")
        skill = skill_base / "skills/personal/SKILL.md"
        settings = cfg_base / "hooks.json"
        settings_body = json.dumps({"hooks": {}})
    elif platform is Platform.ANTIGRAVITY:
        base = (root / ".agents") if scope == "project" else (root / "home/.gemini/config")
        skill = base / "skills/personal/SKILL.md"
        settings = base / "hooks.json"
        settings_body = json.dumps({"personal-hook": {}})
    elif platform is Platform.GROK:
        skill_base = (root / ".agents") if scope == "project" else (root / "home/.agents")
        cfg_base = (root / ".grok") if scope == "project" else (root / "home/.grok")
        skill = skill_base / "skills/personal/SKILL.md"
        settings = cfg_base / "hooks/harness.json"
        settings_body = json.dumps({"hooks": {}})
    else:
        base = (root / ".pi") if scope == "project" else pi_agent
        skill = base / "skills/personal/SKILL.md"
        settings = base / "settings.json"
        settings_body = json.dumps({"theme": "personal"})

    skill.parent.mkdir(parents=True, exist_ok=True)
    skill_body = "---\nname: personal\ndescription: Personal skill.\n---\n"
    skill.write_text(skill_body, encoding="utf-8")
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(settings_body, encoding="utf-8")
    preserved.append((skill, skill_body))
    preserved.append((settings, settings_body))
    return preserved


def _installed_skill_path(project: Path, home: Path, pi_agent: Path, platform: Platform, scope: str) -> Path:
    if platform is Platform.CLAUDE:
        base = (project / ".claude") if scope == "project" else (home / ".claude")
    elif platform is Platform.CHATGPT:
        base = (project / ".agents") if scope == "project" else (home / ".agents")
    elif platform is Platform.ANTIGRAVITY:
        base = (project / ".agents") if scope == "project" else (home / ".gemini/config")
    elif platform is Platform.GROK:
        base = (project / ".agents") if scope == "project" else (home / ".agents")
    else:
        base = (project / ".pi") if scope == "project" else pi_agent
    return base / "skills/audit/SKILL.md"


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI, Platform.ANTIGRAVITY, Platform.GROK])
@pytest.mark.parametrize("scope", ["project", "user"])
def test_audit_upgrades_from_previous_version_and_uninstalls_cleanly(
    tmp_path, monkeypatch, capsys, platform, scope
):
    project = tmp_path / "project"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    pi_agent = tmp_path / "pi-agent"
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_agent))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: home))

    preserved = _seed_unrelated_state(project if scope == "project" else tmp_path, pi_agent, platform, scope)

    previous_root = tmp_path / "prev-audit"
    (previous_root / "chatgpt").mkdir(parents=True)
    previous_skill_bytes = b"---\nname: audit\ndescription: Previous 1.2.2.\ndisable-model-invocation: true\n---\n"
    (previous_root / "SKILL.md").write_bytes(previous_skill_bytes)
    (previous_root / "chatgpt/openai.yaml").write_text(
        "policy:\n  allow_implicit_invocation: false\n", encoding="utf-8"
    )

    current_catalogue = discover()
    previous_catalogue = dict(current_catalogue)
    previous_catalogue["audit"] = replace(
        current_catalogue["audit"],
        version="1.2.2",
        root=previous_root,
    )

    common = [
        *(["--root", str(project)] if scope == "project" else []),
        "--platform", platform.value,
        "--scope", scope,
        "--json",
    ]

    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda: previous_catalogue)
    assert main(["install", "audit", *common]) == 0
    install_result = json.loads(capsys.readouterr().out)
    assert install_result["ok"] is True
    assert install_result["results"][0]["changes"] == [
        {"action": "install", "package": "audit", "reason": "selected"}
    ]
    installed_skill = _installed_skill_path(project, home, pi_agent, platform, scope)
    assert installed_skill.read_bytes() == previous_skill_bytes

    monkeypatch.setattr("harness_cli.installer_cli.discover", lambda: current_catalogue)
    assert main(["upgrade", *common]) == 0
    upgrade_result = json.loads(capsys.readouterr().out)
    assert upgrade_result["ok"] is True
    assert upgrade_result["results"][0]["changes"] == [
        {"action": "upgrade", "package": "audit", "reason": "1.2.2 -> 2.1.1"}
    ]
    assert installed_skill.read_bytes() == (AUDIT_DIR / "SKILL.md").read_bytes()

    openai_dest = installed_skill.parent / "agents/openai.yaml"
    if platform is Platform.CHATGPT:
        assert openai_dest.read_bytes() == (AUDIT_DIR / "chatgpt/openai.yaml").read_bytes()
    else:
        assert not openai_dest.exists()

    for path, expected in preserved:
        assert path.read_text(encoding="utf-8") == expected

    assert main(["uninstall", "audit", *common]) == 0
    uninstall_result = json.loads(capsys.readouterr().out)
    assert uninstall_result["ok"] is True
    assert uninstall_result["results"][0]["changes"] == [
        {"action": "remove", "package": "audit", "reason": ""}
    ]
    assert not installed_skill.exists()
    assert not installed_skill.parent.exists()
    for path, expected in preserved:
        assert path.read_text(encoding="utf-8") == expected
