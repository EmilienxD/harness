from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness_cli import cli
from harness_cli.cli import main
from harness_cli.host_actions import PreparedAction
from harness_cli.installer import (
    CatalogueInstaller,
    Target,
    installed_packages,
)
from harness_cli.manifest import SupportStatus, discover
from harness_cli.platforms import DEFAULT_PLATFORMS, Platform
from harness_cli.receipts import ReceiptStore


GROK_PORTABLE_SKILL_PACKAGES = (
    "audit",
    "breakdown-help-wanted-issue",
    "caveman",
    "cleanup-git",
    "decisions",
    "flush-out-useless-tests",
    "grill-me",
    "grill-me-in-cloud",
    "handoff",
    "handoff-grilling",
    "issue-readers",
    "issue-writers",
    "next-decision",
    "prototype",
    "read-all-adrs",
    "resolving-merge-conflicts",
    "setup-command-aliases",
    "setup-git-worktree-maker",
    "setup-help",
    "setup-text-replacements",
    "stop-overthinking",
    "tdd",
    "todo-hitl",
    "web-toolkit",
    "websearch",
    "writing-adrs",
    "writing-for-agents",
    "zoom-out",
)

GROK_ACTION_PACKAGES = (
    "chrome-devtools",
    "lavish",
    "subagents",
)

GROK_EXPLICIT_UNSUPPORTED_REASONS = {
    "agent-launcher": "temporarily unsupported",
    "usage-limit-wait": "not supported for Grok Build",
    "mid-prompt-skills": "UserPromptSubmit",
}

GROK_HOOK_PACKAGES = (
    "command-guard",
    "no-new-documents",
    "prefer-fewer-comments",
    "enable-desktop-notification",
)


@dataclass
class GrokTestEnv:
    project: Path
    home: Path
    state: Path

    @property
    def store_path(self) -> Path:
        return self.state / "receipts.json"

    def store(self) -> ReceiptStore:
        return ReceiptStore.load(self.store_path)

    def target(
        self, scope: str = "project", platform: Platform | str = Platform.GROK
    ) -> Target:
        return (
            Target.for_user(platform)
            if scope == "user"
            else Target.for_project(self.project, platform)
        )

    def skills_root(self, scope: str = "project") -> Path:
        base = self.home if scope == "user" else self.project
        return base / ".agents/skills"

    def seed_unrelated(self, scope: str = "project") -> list[tuple[Path, str]]:
        skill = self.skills_root(scope) / "personal/SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill_body = "---\nname: personal\ndescription: Personal skill.\n---\n"
        skill.write_text(skill_body, encoding="utf-8")
        return [(skill, skill_body)]

    def cli_args(self, scope: str = "project", *platforms: str) -> list[str]:
        selected = platforms or ("grok",)
        args: list[str] = []
        if scope == "project":
            args.extend(["--root", str(self.project)])
        args.extend(["--scope", scope])
        for platform in selected:
            args.extend(["--platform", platform])
        args.append("--json")
        return args


@pytest.fixture
def grok_env(tmp_path, monkeypatch) -> GrokTestEnv:
    project = tmp_path / "project"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: home))
    return GrokTestEnv(project=project, home=home, state=state)


def test_grok_supported_and_unsupported_catalogue_declarations():
    available = discover()
    supported = {
        name
        for name, tool in available.items()
        if tool.support_for(Platform.GROK).status is SupportStatus.SUPPORTED
    }
    assert supported == {*GROK_PORTABLE_SKILL_PACKAGES, *GROK_ACTION_PACKAGES, *GROK_HOOK_PACKAGES}
    assert len(supported) == 35

    for name, expected_fragment in GROK_EXPLICIT_UNSUPPORTED_REASONS.items():
        support = available[name].support_for(Platform.GROK)
        assert support.status is SupportStatus.UNSUPPORTED
        assert expected_fragment in support.reason

    assert DEFAULT_PLATFORMS == (Platform.CLAUDE, Platform.CHATGPT)


@pytest.mark.parametrize("name", GROK_PORTABLE_SKILL_PACKAGES)
@pytest.mark.parametrize("scope", ("project", "user"))
def test_grok_portable_package_installs_and_removes_cleanly(
    name, scope, grok_env, monkeypatch
):
    available = discover()
    tool = available[name]
    assert tool.support_for(Platform.GROK).status is SupportStatus.SUPPORTED
    monkeypatch.setattr("harness_cli.installer.shutil.which", lambda executable: executable)

    preserved = grok_env.seed_unrelated(scope)
    target = grok_env.target(scope)
    store = grok_env.store()
    installer = CatalogueInstaller(available, target, store)

    installer.reconcile({name})

    owned = installed_packages(target, store)
    assert set(owned) == {name}
    assert owned[name]["version"] == tool.version

    expected_skills = {
        "todo-hitl": {"mark-as-todo-hitl", "address-todo-hitl"},
        "issue-readers": {"address-this", "review-this"},
        "issue-writers": {"to-spec", "draft-issues"},
    }.get(name, {name})
    skills_root = grok_env.skills_root(scope)
    assert {path.parent.name for path in skills_root.glob("*/SKILL.md")} == expected_skills | {"personal"}
    assert not list(skills_root.rglob("openai.yaml"))

    payloads = tool.expand(Platform.GROK, scope)
    installed_paths = [target.destination_path(payload.root, payload.dest) for payload in payloads]
    assert all(path.is_file() for path in installed_paths)

    base = grok_env.home if scope == "user" else grok_env.project
    assert not (base / ".claude").exists()
    assert not (base / ".codex").exists()
    assert not (base / ".pi").exists()
    assert not (base / ".grok").exists()
    assert not (base / ".cursor").exists()

    assert installer.reconcile({name}) == []

    reloaded = grok_env.store()
    CatalogueInstaller(available, target, reloaded).reconcile(set())
    assert not installed_packages(target, reloaded)
    assert all(not path.exists() for path in installed_paths)
    for path, content in preserved:
        assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("platform_arg", ("grok", "cursor"))
@pytest.mark.parametrize("scope", ("project", "user"))
def test_grok_and_cursor_cli_install_uninstall_featured_packages(
    platform_arg, scope, grok_env, monkeypatch, capsys
):
    monkeypatch.setattr("harness_cli.installer.shutil.which", lambda executable: executable)
    monkeypatch.setattr("harness_cli.installer.prepare_host_action", lambda action: PreparedAction(action))
    monkeypatch.setattr("harness_cli.installer.host_action_is_installed", lambda _action: False)
    monkeypatch.setattr("harness_cli.installer.apply_host_action", lambda _prepared: None)
    monkeypatch.setattr("harness_cli.installer.uninstall_host_action", lambda _action: None)
    monkeypatch.setattr(
        "harness_cli.installer.uv_tool_environment",
        lambda action: grok_env.state / "uv-tools" / action.data["package"],
    )
    monkeypatch.setattr("harness_cli.upstream_skills._npm_command", lambda: ["npm"])

    def fake_upstream(command, **kwargs):
        root = Path(kwargs["cwd"]) / ".claude/skills/lavish"
        root.mkdir(parents=True)
        (root / "SKILL.md").write_text("---\nname: lavish\n---\n", encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("harness_cli.upstream_skills.subprocess.run", fake_upstream)

    featured = [
        "lavish",
        "chrome-devtools",
        "websearch",
        "subagents",
        "grill-me-in-cloud",
        "issue-readers",
        "issue-writers",
    ]
    args = grok_env.cli_args(scope, platform_arg)
    assert main(["install", *featured, *args]) == 0
    installed = json.loads(capsys.readouterr().out)
    assert installed["ok"] is True
    assert installed["platforms"] == ["grok"]

    skills_root = grok_env.skills_root(scope)
    expected_dirs = {
        "lavish",
        "chrome-devtools-cli",
        "websearch",
        "subagents-toolkit",
        "connect-agent",
        "reply-to-agent",
        "grill-me-in-cloud",
        "address-this",
        "review-this",
        "to-spec",
        "draft-issues",
    }
    assert {path.parent.name for path in skills_root.glob("*/SKILL.md")} == expected_dirs
    assert not list(skills_root.rglob("openai.yaml"))

    base = grok_env.home if scope == "user" else grok_env.project
    assert (base / ".harness/websearch/INDEX.md").is_file()

    assert main(["uninstall", *featured, *args]) == 0
    removed = json.loads(capsys.readouterr().out)
    assert removed["ok"] is True
    assert not skills_root.exists()
    assert not (base / ".harness/websearch/INDEX.md").exists()


@pytest.mark.parametrize("platform_arg", ("grok", "cursor"))
@pytest.mark.parametrize("scope", ("project", "user"))
def test_grok_cli_lifecycle_list_info_preview_install_upgrade_uninstall(
    platform_arg, scope, grok_env, capsys
):
    preserved = grok_env.seed_unrelated(scope)
    args = grok_env.cli_args(scope, platform_arg)

    assert main(["info", "caveman", "usage-limit-wait", "mid-prompt-skills", "agent-launcher", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["packages"][0]["platforms"]["grok"] == {"status": "supported"}
    for idx in (1, 2, 3):
        assert info["packages"][idx]["platforms"]["grok"]["status"] == "unsupported"

    assert main(["install", "caveman", "--dry-run", *args]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["ok"] is True
    assert dry["dryRun"] is True
    assert dry["platforms"] == ["grok"]
    assert dry["results"][0]["changes"] == [
        {"action": "install", "package": "caveman", "reason": "selected"}
    ]
    assert not (grok_env.skills_root(scope) / "caveman").exists()
    assert not grok_env.store_path.exists()

    assert main(["install", "caveman", *args]) == 0
    inst = json.loads(capsys.readouterr().out)
    assert inst["ok"] is True
    skill = grok_env.skills_root(scope) / "caveman/SKILL.md"
    assert skill.is_file()

    assert main(["list", "--installed", *args]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [p["name"] for p in listed["packages"]] == ["caveman"]
    assert listed["packages"][0]["installed"][0]["platform"] == "grok"

    store = grok_env.store()
    grok_env.target(scope).installation(store)["packages"]["caveman"]["version"] = "1.0.0"
    store.save()
    assert main(["upgrade", *args]) == 0
    upg = json.loads(capsys.readouterr().out)
    assert upg["ok"] is True
    assert upg["results"][0]["changes"][0]["action"] == "upgrade"

    assert main(["uninstall", "caveman", *args]) == 0
    rem = json.loads(capsys.readouterr().out)
    assert rem["ok"] is True
    assert not skill.exists()
    for path, content in preserved:
        assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("package", ("agent-launcher", "usage-limit-wait", "mid-prompt-skills"))
def test_grok_unsupported_packages_fail_standalone_and_skip_in_mixed_install(
    package, grok_env, capsys
):
    assert main(["install", package, *grok_env.cli_args("project", "grok")]) == 1
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False
    assert "none of the requested packages support the selected platforms" in err["error"]["message"]
    assert not (grok_env.project / ".agents").exists()
    assert not (grok_env.project / ".grok").exists()
    assert not (grok_env.project / ".cursor").exists()

    if package == "usage-limit-wait":
        assert main([
            "install", package, *grok_env.cli_args("project", "chatgpt", "grok"),
        ]) == 0
        mixed = json.loads(capsys.readouterr().out)
        assert mixed["ok"] is True
        assert (grok_env.project / ".codex/hooks.json").is_file()
        assert not (grok_env.project / ".grok").exists()
        assert not (grok_env.project / ".cursor").exists()
        grok_result = next(r for r in mixed["results"] if r["platform"] == "grok")
        assert grok_result["changes"] == []
        assert [s["package"] for s in grok_result["skipped"]] == [package]


def test_grok_tui_offers_grok_build_and_badges_unsupported_packages(grok_env, monkeypatch):
    available = discover()
    subset = [
        available["caveman"],
        available["usage-limit-wait"],
        available["mid-prompt-skills"],
        available["agent-launcher"],
    ]
    events = []
    reconciled = {}

    class FakeInput:
        @staticmethod
        def isatty():
            return True

    class FakeUI:
        def __init__(self, read_key):
            pass

        def intro(self, label):
            events.append(("intro", label))

        def multiselect(self, title, options, selected=None, **settings):
            events.append(("multiselect", title, [(o.label, o.badge) for o in options], selected))
            if title == "Select providers":
                assert selected == {0, 1}
                return {4}
            return {0, 1, 2, 3}

        def select(self, title, options, default=0):
            events.append(("select", title))
            return 0

        def note(self, title, lines):
            events.append(("note", title, tuple(lines)))

        def confirm(self, title, default=True):
            return True

        def progress(self, active, complete, action):
            return action()

        def outro(self, message):
            events.append(("outro", message))

    class FakeInstaller:
        def __init__(self, avail, target, store):
            self.target = target

        def plan(self, requested):
            return [], [cli.Change("install", name, "selected") for name in sorted(requested)]

        def conflicts(self, requested):
            return []

        def unowned_host_products(self, requested):
            return {}

        def reconcile(self, requested, overwrite=(), adopt=()):
            reconciled[self.target.platform] = set(requested)

    monkeypatch.setattr(cli.sys, "stdin", FakeInput())
    monkeypatch.setattr(cli, "discover", lambda: {t.name: t for t in subset})
    monkeypatch.setattr(cli, "terminal_keys", lambda: nullcontext(lambda: ""))
    monkeypatch.setattr(cli, "TerminalUI", FakeUI)
    monkeypatch.setattr(cli, "installation_lock", nullcontext)
    monkeypatch.setattr(cli, "CatalogueInstaller", FakeInstaller)
    monkeypatch.setattr(
        cli,
        "reconcile_targets",
        lambda requests, overwrite=(), adopt=(): [
            installer.reconcile(requested, overwrite=overwrite, adopt=adopt)
            for installer, requested in requests
        ],
    )
    monkeypatch.setattr(cli.ReceiptStore, "load", lambda: object())
    monkeypatch.setattr(cli, "installed_packages", lambda target, store: {})

    assert cli.catalogue_menu(root=grok_env.project) == 0
    provider_step = next(e for e in events if e[0] == "multiselect" and e[1] == "Select providers")
    assert [label for label, _ in provider_step[2]] == [
        "Claude Code", "ChatGPT", "Pi", "Antigravity", "Grok Build",
    ]
    pkg_step = next(e for e in events if e[0] == "multiselect" and e[1] == "Select packages")
    badges = dict(pkg_step[2])
    assert badges["caveman"] == ""
    assert badges["usage-limit-wait"] == "Grok Build not supported"
    assert badges["mid-prompt-skills"] == "Grok Build not supported"
    assert badges["agent-launcher"] == "Grok Build not supported"
    assert reconciled == {Platform.GROK: {"caveman"}}


def test_grok_shares_agents_skills_cleanly_across_providers_project_and_user(
    grok_env, capsys
):
    project = grok_env.project
    canonical = project / ".agents/skills/caveman/SKILL.md"
    openai_yaml = project / ".agents/skills/caveman/agents/openai.yaml"
    claude_link = project / ".claude/skills/caveman"

    assert main([
        "install", "caveman", "--skill-mode", "symlink",
        *grok_env.cli_args("project", "claude", "chatgpt", "antigravity", "grok"),
    ]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert canonical.is_file()
    assert openai_yaml.is_file()
    assert claude_link.is_symlink()

    assert main(["uninstall", "caveman", *grok_env.cli_args("project", "chatgpt")]) == 0
    capsys.readouterr()
    assert canonical.is_file()
    assert not openai_yaml.exists()

    assert main(["uninstall", "caveman", *grok_env.cli_args("project", "claude")]) == 0
    capsys.readouterr()
    assert canonical.is_file()
    assert not claude_link.is_symlink()

    assert main(["uninstall", "caveman", *grok_env.cli_args("project", "antigravity")]) == 0
    capsys.readouterr()
    assert canonical.is_file()

    assert main(["uninstall", "caveman", *grok_env.cli_args("project", "grok")]) == 0
    capsys.readouterr()
    assert not canonical.exists()
    assert not (project / ".agents").exists()

    user_skill = grok_env.home / ".agents/skills/caveman/SKILL.md"
    user_openai = grok_env.home / ".agents/skills/caveman/agents/openai.yaml"
    assert main(["install", "caveman", *grok_env.cli_args("user", "chatgpt", "cursor")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert user_skill.is_file()
    assert user_openai.is_file()

    assert main(["uninstall", "caveman", *grok_env.cli_args("user", "chatgpt")]) == 0
    capsys.readouterr()
    assert user_skill.is_file()
    assert not user_openai.exists()

    assert main(["uninstall", "caveman", *grok_env.cli_args("user", "grok")]) == 0
    capsys.readouterr()
    assert not user_skill.exists()
