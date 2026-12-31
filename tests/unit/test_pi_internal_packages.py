"""Shared Pi helper selection and receipt-driven removal."""
from dataclasses import replace

import pytest

from harness_cli.installer import CatalogueInstaller, Target
from harness_cli.manifest import SupportStatus, discover
from harness_cli.platforms import Platform, get_adapter
from harness_cli.receipts import ReceiptStore
from harness_cli.pi_packages import package_root


TRANSPORT_ONLY = {
    "command-guard", "prefer-fewer-comments", "no-new-documents",
    "enable-desktop-notification",
}


@pytest.mark.parametrize("scope", ("project", "user"))
def test_pi_support_destination_and_placeholders(tmp_path, monkeypatch, scope):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    target = (
        Target.for_user(Platform.PI)
        if scope == "user"
        else Target.for_project(tmp_path / "project", Platform.PI)
    )
    assert target.destination_path("support", "helper.py") == target.install_root / "harness/helper.py"
    with pytest.raises(ValueError, match="Pi does not support the hooks destination"):
        target.destination_path("hooks", "helper.py")
    assert target.adapter.placeholders(target.scope_root, target.is_user) == {
        "${PLATFORM_DIR}": target.install_root.as_posix(),
        "${SKILLS_DIR}": (target.install_root / "skills").as_posix(),
        "${SUPPORT_DIR}": (target.install_root / "harness").as_posix(),
    }


@pytest.mark.parametrize("platform", (Platform.CLAUDE, Platform.CHATGPT))
def test_hook_providers_keep_their_hook_destination(tmp_path, platform):
    adapter = get_adapter(platform)
    assert adapter.destination_root(tmp_path, False, "hooks") == adapter.platform_root(tmp_path, False) / "hooks"
    assert "${HOOKS_DIR}" in adapter.placeholders(tmp_path, False)
    with pytest.raises(ValueError, match="unknown destination root"):
        adapter.destination_root(tmp_path, False, "support")


@pytest.fixture
def file_catalogue(monkeypatch, tmp_path):
    from harness_cli.host_actions import PreparedAction
    monkeypatch.setattr("harness_cli.installer.prepare_host_action", lambda action: PreparedAction(action))
    monkeypatch.setattr("harness_cli.installer.host_action_is_installed", lambda _: False)
    monkeypatch.setattr("harness_cli.installer.apply_host_action", lambda _: None)
    monkeypatch.setattr("harness_cli.installer.uninstall_host_action", lambda _: None)
    monkeypatch.setattr("harness_cli.installer.uv_tool_environment", lambda action: tmp_path / action.data["package"])
    return {
        name: replace(tool, actions=tool.actions if name == "subagents" else (), requires=())
        for name, tool in discover().items()
    }


@pytest.mark.parametrize("scope", ("project", "user"))
def test_fresh_pi_catalogue_installs_without_a_hooks_directory(tmp_path, monkeypatch, scope, file_catalogue):
    available = file_catalogue
    selected = {
        name for name, tool in available.items()
        if tool.support_for(Platform.PI).status is SupportStatus.SUPPORTED
    }
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    target = (
        Target.for_user(Platform.PI)
        if scope == "user"
        else Target.for_project(tmp_path / "project", Platform.PI)
    )
    installer = CatalogueInstaller(available, target, ReceiptStore.load(tmp_path / "receipts.json"))

    installer.reconcile(selected)

    assert selected <= set(installer.installation["packages"])
    assert not (target.install_root / "hooks").exists()
    command_skills = {
        "auto": ("auto",),
        "no-new-documents": ("approve-doc-draft", "reject-doc-draft"),
        "enable-desktop-notification": ("enable-desktop-notification",),
    }
    for package, names in command_skills.items():
        installed = package_root(target.install_root, package)
        assert (installed / "extensions").is_dir(), package
        for name in names:
            assert not (installed / "skills" / name).exists(), (package, name)
    # Standalone issue-writers skills install directly under skills/ with zero Pi extensions.
    for skill_name in ("to-spec", "draft-issues"):
        assert (target.install_root / "skills" / skill_name / "SKILL.md").is_file()
    assert not package_root(target.install_root, "issue-writers").exists()
    paired = package_root(target.install_root, "subagents")
    assert not (paired / "extensions").exists()
    assert {p.name for p in (paired / "skills").iterdir()} == {"subagents-toolkit", "connect-agent", "reply-to-agent"}
    for skill in (paired / "skills").iterdir():
        assert (skill / "scripts/runtime.json").is_file()
    assert (package_root(target.install_root, "pi-transport") / "harness/pi-transport/transport.ts").is_file()
    assert (package_root(target.install_root, "command-guard") / "extensions/.harness-command-guard/index.ts").is_file()
    for name in selected:
        for payload in installer._payloads(available[name]):
            assert payload.root != "hooks", name
            assert target.destination_path(payload.root, payload.dest).is_file(), (name, payload.dest)

    installer.reconcile(set())

    assert installer.installation["packages"] == {}
    assert not (target.install_root / "harness/pi-transport").exists()
    assert not (target.install_root / "hooks").exists()


@pytest.mark.parametrize("name", sorted(TRANSPORT_ONLY))
def test_tools_install_only_their_required_shared_helpers(tmp_path, name):
    # These checks exercise file/dependency ownership, not host product actions.
    available = {key: replace(tool, actions=()) for key, tool in discover().items()}
    installer = CatalogueInstaller(
        available, Target.for_project(tmp_path / "project", Platform.PI),
        ReceiptStore.load(tmp_path / "receipts.json"),
    )
    expected = {name, "pi-transport"}

    installer.reconcile({name})

    assert set(installer.installation["packages"]) == expected
    support = package_root(installer.target.install_root, name) / "harness"
    assert (support / "pi-transport/transport.ts").is_file()
    assert not (support / "pi-issue-workflows/workflows.ts").exists()
    installer.reconcile(set())
    assert installer.installation["packages"] == {}
    assert not (support / "pi-transport").exists()


def test_shared_transport_survives_removal_of_other_helper_families(tmp_path, file_catalogue):
    available = file_catalogue
    installer = CatalogueInstaller(
        available, Target.for_project(tmp_path / "project", Platform.PI),
        ReceiptStore.load(tmp_path / "receipts.json"),
    )
    installer.reconcile({"subagents", "command-guard"})
    installer.reconcile({"command-guard"})
    platform = installer.target.install_root
    assert not package_root(platform, "pi-subagents-toolkit").exists()
    assert (package_root(platform, "command-guard") / "harness/pi-transport/transport.ts").is_file()
    installer.reconcile(set())
    assert not package_root(platform, "pi-transport").exists()


@pytest.mark.parametrize("platform", [Platform.CLAUDE, Platform.CHATGPT, Platform.PI])
def test_issue_packages_install_without_internal_dependencies(tmp_path, platform):
    available = {key: replace(tool, requires=()) for key, tool in discover().items()}
    installer = CatalogueInstaller(
        available, Target.for_project(tmp_path / "project", platform),
        ReceiptStore.load(tmp_path / "receipts.json"),
    )
    installer.reconcile({"issue-readers", "issue-writers"})
    assert set(installer.installation["packages"]) == {"issue-readers", "issue-writers"}
    installer.reconcile({"issue-readers"})
    assert set(installer.installation["packages"]) == {"issue-readers"}
    installer.reconcile(set())
    assert installer.installation["packages"] == {}
