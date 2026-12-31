"""First-class Antigravity installer target, package matrix, and Codex shared-ownership tests."""

from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest

from harness_cli import cli
from harness_cli.cli import main
from harness_cli.installer import (
    CatalogueInstaller,
    InstallError,
    Target,
    UnownedFileError,
    installed_packages,
    reconcile_targets,
)
from harness_cli.manifest import SupportStatus, discover, load_tool
from harness_cli.platforms import DEFAULT_PLATFORMS, Platform, get_adapter
from harness_cli.receipts import ReceiptStore


ANTIGRAVITY_PORTABLE_PACKAGES = (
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

ANTIGRAVITY_HOOK_PACKAGES = (
    "command-guard",
    "prefer-fewer-comments",
    "enable-desktop-notification",
    "mid-prompt-skills",
)

UNSUPPORTED_HOOK_PACKAGES = (
    "no-new-documents",
    "redirect-subagents",
    "usage-limit-wait",
    "aboard",
)


def _synthetic_shared_skill(tmp_path: Path, name: str, version: str, body: str, *, starter: bool = False):
    root = tmp_path / f"pkg-{name}-{version}"
    (root / "chatgpt").mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text(body, encoding="utf-8")
    (root / "chatgpt/openai.yaml").write_text(
        f"interface:\n  display_name: {name}\npolicy:\n  allow_implicit_invocation: false\n",
        encoding="utf-8",
    )
    starter_line = "starter = true\n" if starter else ""
    (root / "harness.toml").write_text(
        f'name = "{name}"\n'
        f'version = "{version}"\n'
        'description = "Synthetic shared skill"\n\n'
        '[platforms.claude]\nstatus = "supported"\n\n'
        '[platforms.chatgpt]\nstatus = "supported"\n\n'
        '[platforms.antigravity]\nstatus = "supported"\n\n'
        '[[files]]\n'
        'src = "SKILL.md"\n'
        f'dest = "{name}/SKILL.md"\n'
        'root = "skills"\n'
        f"{starter_line}\n"
        '[[files]]\n'
        'src = "chatgpt/openai.yaml"\n'
        f'dest = "{name}/agents/openai.yaml"\n'
        'root = "skills"\n'
        'platforms = ["chatgpt"]\n',
        encoding="utf-8",
    )
    return load_tool(root)


def test_antigravity_supported_set_matches_skills_hooks_and_launcher_exactly():
    available = discover()
    supported = {
        name
        for name, tool in available.items()
        if tool.support_for(Platform.ANTIGRAVITY).status is SupportStatus.SUPPORTED
    }
    assert supported == {
        *ANTIGRAVITY_PORTABLE_PACKAGES,
        *ANTIGRAVITY_HOOK_PACKAGES,
        "agent-launcher",
        "chrome-devtools",
        "lavish",
        "subagents",
    }
    assert len(supported) == 36
    for hook_pkg in UNSUPPORTED_HOOK_PACKAGES:
        assert available[hook_pkg].support_for(Platform.ANTIGRAVITY).status is SupportStatus.UNSUPPORTED
    assert DEFAULT_PLATFORMS == (Platform.CLAUDE, Platform.CHATGPT)


def test_antigravity_adapter_paths_and_local_config_rejection(antigravity_env):
    adapter = get_adapter(Platform.ANTIGRAVITY)
    assert adapter.product_name == "Antigravity"

    project_target = antigravity_env.target("project")
    assert project_target.install_root == antigravity_env.project.resolve() / ".agents"
    assert project_target.destination_path("skills", "audit/SKILL.md") == (
        antigravity_env.project.resolve() / ".agents/skills/audit/SKILL.md"
    )
    assert project_target.settings_path == antigravity_env.project.resolve() / ".agents/hooks.json"

    user_target = antigravity_env.target("user")
    assert user_target.install_root == antigravity_env.home.resolve() / ".gemini/config"
    assert user_target.destination_path("skills", "audit/SKILL.md") == (
        antigravity_env.home.resolve() / ".gemini/config/skills/audit/SKILL.md"
    )
    assert user_target.settings_path == antigravity_env.home.resolve() / ".gemini/config/hooks.json"
    assert user_target.destination_path("workspace", ".harness/websearch/INDEX.md") == (
        antigravity_env.home.resolve() / ".harness/websearch/INDEX.md"
    )

    with pytest.raises(ValueError, match="--local is not supported for the Antigravity target"):
        adapter.config_path(antigravity_env.project, False, True)


@pytest.mark.parametrize("name", ANTIGRAVITY_PORTABLE_PACKAGES)
@pytest.mark.parametrize("scope", ("project", "user"))
def test_antigravity_portable_package_installs_and_removes_cleanly(
    name, scope, antigravity_env, monkeypatch
):
    available = discover()
    tool = available[name]
    assert tool.support_for(Platform.ANTIGRAVITY).status is SupportStatus.SUPPORTED
    monkeypatch.setattr("harness_cli.installer.shutil.which", lambda executable: executable)

    preserved = antigravity_env.seed_unrelated(scope)
    target = antigravity_env.target(scope)
    store = antigravity_env.store()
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
    skills_root = antigravity_env.skills_root(scope)
    assert {path.parent.name for path in skills_root.glob("*/SKILL.md")} == expected_skills | {"personal"}
    assert not list(skills_root.rglob("openai.yaml"))

    payloads = tool.expand(Platform.ANTIGRAVITY, scope)
    installed_paths = [target.destination_path(payload.root, payload.dest) for payload in payloads]
    assert all(path.is_file() for path in installed_paths)
    expected_support = {
        "cleanup-git": {"inventory.py"},
        "grill-me-in-cloud": {"grill.py"},
        "issue-readers": {"issue_context.py"},
        "issue-writers": {"issues_core.py", "issue_drafts.py", "check_draft_storage.py", "publishing.md"},
        "tdd": {"tests.md", "mocking.md"},
        "prototype": {"LOGIC.md", "UI.md"},
        "writing-for-agents": {"SKILL-MECHANICS.md"},
        "websearch": {"INDEX.md"},
    }.get(name, set())
    assert {path.name for path in installed_paths if path.name != "SKILL.md"} == expected_support

    # No other provider roots created.
    base = antigravity_env.home if scope == "user" else antigravity_env.project
    assert not (base / ".claude").exists()
    assert not (base / ".codex").exists()
    assert not (base / ".pi").exists()

    # Repeat install is a no-op.
    assert installer.reconcile({name}) == []

    # Receipt-driven uninstall removes all owned files and preserves unrelated skill & hooks.json.
    reloaded = antigravity_env.store()
    CatalogueInstaller(available, target, reloaded).reconcile(set())
    assert not installed_packages(target, reloaded)
    assert all(not path.exists() for path in installed_paths)
    for path, content in preserved:
        assert path.read_text(encoding="utf-8") == content


def test_antigravity_project_at_home_has_distinct_receipt_from_user_scope(antigravity_env):
    available = discover()
    store = antigravity_env.store()
    project_at_home = Target.for_project(antigravity_env.home, Platform.ANTIGRAVITY)
    user_target = Target.for_user(Platform.ANTIGRAVITY)

    CatalogueInstaller(available, project_at_home, store).reconcile({"caveman"})
    CatalogueInstaller(available, user_target, store).reconcile({"tdd"})

    assert (antigravity_env.home / ".agents/skills/caveman/SKILL.md").is_file()
    assert (antigravity_env.home / ".gemini/config/skills/tdd/SKILL.md").is_file()
    assert set(installed_packages(project_at_home, store)) == {"caveman"}
    assert set(installed_packages(user_target, store)) == {"tdd"}

    CatalogueInstaller(available, project_at_home, store).reconcile(set())
    assert not (antigravity_env.home / ".agents/skills/caveman").exists()
    assert (antigravity_env.home / ".gemini/config/skills/tdd/SKILL.md").is_file()


@pytest.mark.parametrize("scope", ("project", "user"))
def test_cli_lifecycle_list_info_preview_install_upgrade_uninstall(
    scope, antigravity_env, capsys
):
    preserved = antigravity_env.seed_unrelated(scope)
    args = antigravity_env.cli_args(scope)

    # Info reports Antigravity support accurately.
    assert main(["info", "caveman", "no-new-documents", "--json"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["packages"][0]["platforms"]["antigravity"] == {"status": "supported"}
    assert info["packages"][1]["platforms"]["antigravity"]["status"] == "unsupported"

    # Dry-run previews without writing files or receipts.
    assert main(["install", "caveman", "--dry-run", *args]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["ok"] is True
    assert dry["dryRun"] is True
    assert dry["platforms"] == ["antigravity"]
    assert dry["results"][0]["changes"] == [
        {"action": "install", "package": "caveman", "reason": "selected"}
    ]
    assert not (antigravity_env.skills_root(scope) / "caveman").exists()
    assert not antigravity_env.store_path.exists()

    # Install writes only Antigravity skill files.
    assert main(["install", "caveman", *args]) == 0
    inst = json.loads(capsys.readouterr().out)
    assert inst["ok"] is True
    skill = antigravity_env.skills_root(scope) / "caveman/SKILL.md"
    assert skill.is_file()

    # List --installed reports Antigravity installation state.
    assert main(["list", "--installed", *args]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [p["name"] for p in listed["packages"]] == ["caveman"]
    assert listed["packages"][0]["installed"][0]["platform"] == "antigravity"

    # Upgrade from an older version recorded in receipt updates cleanly.
    store = antigravity_env.store()
    antigravity_env.target(scope).installation(store)["packages"]["caveman"]["version"] = "1.0.0"
    store.save()
    assert main(["upgrade", *args]) == 0
    upg = json.loads(capsys.readouterr().out)
    assert upg["ok"] is True
    assert upg["results"][0]["changes"][0]["action"] == "upgrade"

    # Uninstall cleans up and preserves unrelated files.
    assert main(["uninstall", "caveman", *args]) == 0
    rem = json.loads(capsys.readouterr().out)
    assert rem["ok"] is True
    assert not skill.exists()
    for path, content in preserved:
        assert path.read_text(encoding="utf-8") == content


def test_default_platforms_and_unsupported_hook_behavior_stay_intact(antigravity_env, capsys):
    # Omitted --platform still selects only Claude Code and ChatGPT.
    assert main(["install", "caveman", "--root", str(antigravity_env.project), "--dry-run", "--json"]) == 0
    default_plan = json.loads(capsys.readouterr().out)
    assert default_plan["platforms"] == ["claude", "chatgpt"]

    # Unsupported hook package alone on Antigravity fails cleanly and touches nothing.
    assert main(["install", "no-new-documents", *antigravity_env.cli_args("project")]) == 1
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False
    assert "none of the requested packages support the selected platforms" in err["error"]["message"]
    assert not (antigravity_env.project / ".agents").exists()

    # Unsupported hook package across chatgpt + antigravity installs Codex hooks only, never .agents/hooks.json.
    assert main([
        "install", "no-new-documents", *antigravity_env.cli_args("project", "chatgpt", "antigravity"),
    ]) == 0
    mixed = json.loads(capsys.readouterr().out)
    assert mixed["ok"] is True
    assert (antigravity_env.project / ".codex/hooks.json").is_file()
    assert not (antigravity_env.project / ".agents/hooks.json").exists()
    assert not (antigravity_env.project / ".agents/hooks").exists()
    ag_result = next(r for r in mixed["results"] if r["platform"] == "antigravity")
    assert ag_result["changes"] == []
    assert [s["package"] for s in ag_result["skipped"]] == ["no-new-documents"]


def test_tui_offers_antigravity_explicitly_and_marks_unsupported_packages(antigravity_env, monkeypatch):
    available = discover()
    subset = [available["caveman"], available["no-new-documents"]]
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
                return {3}  # Antigravity only
            return {0, 1}  # Select both caveman and command-guard

        def select(self, title, options, default=0):
            events.append(("select", title))
            return 0  # Project scope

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

    assert cli.catalogue_menu(root=antigravity_env.project) == 0
    provider_step = next(e for e in events if e[0] == "multiselect" and e[1] == "Select providers")
    assert [label for label, _ in provider_step[2]] == ["Claude Code", "ChatGPT", "Pi", "Antigravity"]
    pkg_step = next(e for e in events if e[0] == "multiselect" and e[1] == "Select packages")
    badges = dict(pkg_step[2])
    assert badges["caveman"] == ""
    assert badges["no-new-documents"] == "Antigravity not supported"
    summary = next(e for e in events if e[0] == "note" and e[1] == "Installation Summary")
    assert any("no-new-documents: skipped for Antigravity" in line for line in summary[2])
    assert reconciled == {Platform.ANTIGRAVITY: {"caveman"}}


# ---------------------------------------------------------------------------
# Shared .agents/skills/ ownership matrix: Codex (chatgpt) + Antigravity
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("install_order", [("chatgpt", "antigravity"), ("antigravity", "chatgpt")])
@pytest.mark.parametrize("uninstall_order", [("chatgpt", "antigravity"), ("antigravity", "chatgpt")])
def test_codex_antigravity_sequential_install_and_uninstall_orders(
    install_order, uninstall_order, antigravity_env, capsys
):
    project = antigravity_env.project
    skill_md = project / ".agents/skills/cleanup-git/SKILL.md"
    script_py = project / ".agents/skills/cleanup-git/scripts/inventory.py"
    openai_yaml = project / ".agents/skills/cleanup-git/agents/openai.yaml"

    # Install first provider, then second provider, then repeat both.
    for platform in install_order:
        assert main(["install", "cleanup-git", *antigravity_env.cli_args("project", platform)]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True
    for platform in install_order:
        assert main(["install", "cleanup-git", *antigravity_env.cli_args("project", platform)]) == 0
        repeat = json.loads(capsys.readouterr().out)
        assert repeat["ok"] is True
        assert repeat["summary"]["changes"] == 0

    assert skill_md.is_file()
    assert script_py.is_file()
    assert openai_yaml.is_file()

    # Remove first owner: shared skill + script survive; openai.yaml survives iff chatgpt remains.
    first_removed, second_removed = uninstall_order
    assert main(["uninstall", "cleanup-git", *antigravity_env.cli_args("project", first_removed)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert skill_md.is_file()
    assert script_py.is_file()
    assert openai_yaml.is_file() is (second_removed == "chatgpt")

    # Remove final owner: shared tree is removed cleanly.
    assert main(["uninstall", "cleanup-git", *antigravity_env.cli_args("project", second_removed)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not skill_md.exists()
    assert not script_py.exists()
    assert not openai_yaml.exists()
    assert not (project / ".agents/skills/cleanup-git").exists()


@pytest.mark.parametrize("pair", [("chatgpt", "antigravity"), ("antigravity", "chatgpt")])
def test_codex_antigravity_simultaneous_install_and_uninstall(pair, antigravity_env, capsys):
    project = antigravity_env.project
    assert main(["install", "todo-hitl", *antigravity_env.cli_args("project", *pair)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is True
    for skill in ("mark-as-todo-hitl", "address-todo-hitl"):
        assert (project / f".agents/skills/{skill}/SKILL.md").is_file()
        assert (project / f".agents/skills/{skill}/agents/openai.yaml").is_file()

    assert main(["uninstall", "todo-hitl", *antigravity_env.cli_args("project", *pair)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not (project / ".agents").exists()


def test_codex_antigravity_preexisting_identical_file_remains_unowned_on_uninstall(
    antigravity_env, capsys
):
    project = antigravity_env.project
    source = discover()["caveman"].root / "SKILL.md"
    dest = project / ".agents/skills/caveman/SKILL.md"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(source.read_bytes())

    assert main(["install", "caveman", *antigravity_env.cli_args("project", "chatgpt", "antigravity")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert (project / ".agents/skills/caveman/agents/openai.yaml").is_file()

    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "chatgpt", "antigravity")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    # Pre-existing identical SKILL.md was not owned by Harness and survives; openai.yaml is gone.
    assert dest.read_bytes() == source.read_bytes()
    assert not (project / ".agents/skills/caveman/agents/openai.yaml").exists()


def test_codex_antigravity_preexisting_differing_file_requires_overwrite_and_rolls_back(
    antigravity_env, capsys
):
    project = antigravity_env.project
    dest = project / ".agents/skills/caveman/SKILL.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("user-authored skill", encoding="utf-8")

    args = ["install", "caveman", *antigravity_env.cli_args("project", "chatgpt", "antigravity")]
    assert main(args) == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["ok"] is False
    assert "unowned file" in failed["results"][0]["error"]
    assert dest.read_text(encoding="utf-8") == "user-authored skill"
    assert not (project / ".agents/skills/caveman/agents/openai.yaml").exists()
    assert not antigravity_env.store_path.exists()

    assert main([*args, "--overwrite"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert dest.read_bytes() == (discover()["caveman"].root / "SKILL.md").read_bytes()

    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "chatgpt", "antigravity")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert not dest.exists()


def test_codex_antigravity_user_modified_owned_file_blocks_second_provider_and_survives_uninstall(
    antigravity_env, capsys
):
    project = antigravity_env.project
    dest = project / ".agents/skills/caveman/SKILL.md"

    assert main(["install", "caveman", *antigravity_env.cli_args("project", "chatgpt")]) == 0
    capsys.readouterr()
    dest.write_text("user edited installed skill", encoding="utf-8")

    # Even with --overwrite, installing Antigravity refuses to clobber a modified Harness-owned file.
    assert main(["install", "caveman", "--overwrite", *antigravity_env.cli_args("project", "antigravity")]) == 1
    failed = json.loads(capsys.readouterr().out)
    assert "refusing to overwrite modified file" in failed["results"][0]["error"]
    assert dest.read_text(encoding="utf-8") == "user edited installed skill"

    # Uninstalling Codex removes openai.yaml but preserves the user's edited SKILL.md.
    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "chatgpt")]) == 0
    capsys.readouterr()
    assert dest.read_text(encoding="utf-8") == "user edited installed skill"
    assert not (project / ".agents/skills/caveman/agents/openai.yaml").exists()


@pytest.mark.parametrize("first_platform,second_platform", [
    (Platform.CHATGPT, Platform.ANTIGRAVITY),
    (Platform.ANTIGRAVITY, Platform.CHATGPT),
])
def test_codex_antigravity_version_skew_upgrade_and_downgrade_protection(
    first_platform, second_platform, antigravity_env, tmp_path
):
    v1 = _synthetic_shared_skill(tmp_path, "skew", "1.0.0", "version 1 body\n")
    v2 = _synthetic_shared_skill(tmp_path, "skew", "2.0.0", "version 2 body\n")
    store = antigravity_env.store()
    first_target = Target.for_project(antigravity_env.project, first_platform)
    second_target = Target.for_project(antigravity_env.project, second_platform)
    skill_md = antigravity_env.project / ".agents/skills/skew/SKILL.md"
    openai_yaml = antigravity_env.project / ".agents/skills/skew/agents/openai.yaml"

    # First provider installs v1.0.0; second provider installs v2.0.0 -> updates shared file cleanly.
    CatalogueInstaller({v1.name: v1}, first_target, store).reconcile({v1.name})
    assert skill_md.read_text(encoding="utf-8") == "version 1 body\n"

    CatalogueInstaller({v2.name: v2}, second_target, store).reconcile({v2.name})
    assert skill_md.read_text(encoding="utf-8") == "version 2 body\n"
    assert openai_yaml.is_file()

    # Upgrading first provider to v2.0.0 succeeds cleanly.
    CatalogueInstaller({v2.name: v2}, first_target, store).reconcile({v2.name})
    assert skill_md.read_text(encoding="utf-8") == "version 2 body\n"

    # Removing first then second cleanly removes the shared file.
    CatalogueInstaller({v2.name: v2}, first_target, store).reconcile(set())
    assert skill_md.is_file()
    CatalogueInstaller({v2.name: v2}, second_target, store).reconcile(set())
    assert not skill_md.exists()

    # Reverse skew: first installs v2.0.0, then older v1.0.0 for second must NOT downgrade it.
    CatalogueInstaller({v2.name: v2}, first_target, store).reconcile({v2.name})
    with pytest.raises(InstallError, match="cannot downgrade shared skew file"):
        CatalogueInstaller({v1.name: v1}, second_target, store).reconcile({v1.name})
    assert skill_md.read_text(encoding="utf-8") == "version 2 body\n"
    assert not installed_packages(second_target, store)


def test_codex_antigravity_shared_unmodified_and_edited_starters_upgrade_and_uninstall(
    antigravity_env, tmp_path
):
    v1 = _synthetic_shared_skill(tmp_path, "starter-skill", "1.0.0", "default v1\n", starter=True)
    v2 = _synthetic_shared_skill(tmp_path, "starter-skill", "2.0.0", "default v2\n", starter=True)
    store = antigravity_env.store()
    cg = Target.for_project(antigravity_env.project, Platform.CHATGPT)
    ag = Target.for_project(antigravity_env.project, Platform.ANTIGRAVITY)
    skill_md = antigravity_env.project / ".agents/skills/starter-skill/SKILL.md"
    update_copy = antigravity_env.project / ".agents/skills/starter-skill/SKILL.harness-new.md"

    # 1. Both install v1 (unmodified starter), then both upgrade to v2 -> updated in place, no .harness-new!
    reconcile_targets([
        (CatalogueInstaller({v1.name: v1}, cg, store), {v1.name}),
        (CatalogueInstaller({v1.name: v1}, ag, store), {v1.name}),
    ])
    cg_up = CatalogueInstaller({v2.name: v2}, cg, store)
    ag_up = CatalogueInstaller({v2.name: v2}, ag, store)
    reconcile_targets([(cg_up, {v2.name}), (ag_up, {v2.name})])
    assert skill_md.read_text(encoding="utf-8") == "default v2\n"
    assert not update_copy.exists()
    assert cg_up.preserved_starters == []
    assert ag_up.preserved_starters == []

    # 2. User edits starter, then both upgrade to v3 -> edited starter preserved, .harness-new written!
    v3 = _synthetic_shared_skill(tmp_path, "starter-skill", "3.0.0", "default v3\n", starter=True)
    skill_md.write_text("team custom starter\n", encoding="utf-8")
    cg_up3 = CatalogueInstaller({v3.name: v3}, cg, store)
    ag_up3 = CatalogueInstaller({v3.name: v3}, ag, store)
    reconcile_targets([(cg_up3, {v3.name}), (ag_up3, {v3.name})])
    assert skill_md.read_text(encoding="utf-8") == "team custom starter\n"
    assert update_copy.read_text(encoding="utf-8") == "default v3\n"
    assert len(cg_up3.preserved_starters) == 1
    assert len(ag_up3.preserved_starters) == 1

    # 3. Uninstall Codex first, then Antigravity -> edited starter survives, .harness-new removed by final owner!
    CatalogueInstaller({v3.name: v3}, cg, store).reconcile(set())
    assert skill_md.read_text(encoding="utf-8") == "team custom starter\n"
    assert update_copy.is_file()
    assert not (antigravity_env.project / ".agents/skills/starter-skill/agents/openai.yaml").exists()

    CatalogueInstaller({v3.name: v3}, ag, store).reconcile(set())
    assert skill_md.read_text(encoding="utf-8") == "team custom starter\n"
    assert not update_copy.exists()


def test_claude_symlink_codex_and_antigravity_three_way_shared_skill_ownership(
    antigravity_env, capsys
):
    project = antigravity_env.project
    canonical = project / ".agents/skills/caveman/SKILL.md"
    openai_yaml = project / ".agents/skills/caveman/agents/openai.yaml"
    claude_link = project / ".claude/skills/caveman"

    assert main([
        "install", "caveman", "--skill-mode", "symlink",
        *antigravity_env.cli_args("project", "claude", "chatgpt", "antigravity"),
    ]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert canonical.is_file()
    assert openai_yaml.is_file()
    assert claude_link.is_symlink()

    # Uninstall chatgpt: openai.yaml gone, canonical + claude link intact.
    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "chatgpt")]) == 0
    capsys.readouterr()
    assert canonical.is_file()
    assert not openai_yaml.exists()
    assert claude_link.is_symlink()

    # Uninstall claude: symlink gone, canonical intact for antigravity.
    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "claude")]) == 0
    capsys.readouterr()
    assert canonical.is_file()
    assert not claude_link.is_symlink()

    # Uninstall antigravity (final owner): canonical removed cleanly.
    assert main(["uninstall", "caveman", *antigravity_env.cli_args("project", "antigravity")]) == 0
    capsys.readouterr()
    assert not canonical.exists()
    assert not (project / ".agents").exists()
