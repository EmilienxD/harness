import json
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from harness_cli import host_actions, pi_packages
from harness_cli.installer import Target
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore


@dataclass
class AntigravityTestEnv:
    """Isolated project, user home, and receipt state for Antigravity installer tests."""

    project: Path
    home: Path
    state: Path

    @property
    def store_path(self) -> Path:
        return self.state / "receipts.json"

    def store(self) -> ReceiptStore:
        return ReceiptStore.load(self.store_path)

    def target(
        self, scope: str = "project", platform: Platform | str = Platform.ANTIGRAVITY
    ) -> Target:
        return (
            Target.for_user(platform)
            if scope == "user"
            else Target.for_project(self.project, platform)
        )

    def skills_root(self, scope: str = "project") -> Path:
        return (
            self.home / ".gemini/config/skills"
            if scope == "user"
            else self.project / ".agents/skills"
        )

    def hooks_path(self, scope: str = "project") -> Path:
        return (
            self.home / ".gemini/config/hooks.json"
            if scope == "user"
            else self.project / ".agents/hooks.json"
        )

    def seed_unrelated(self, scope: str = "project") -> list[tuple[Path, str]]:
        skill = self.skills_root(scope) / "personal/SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill_body = "---\nname: personal\ndescription: Personal skill.\n---\n"
        skill.write_text(skill_body, encoding="utf-8")
        hooks = self.hooks_path(scope)
        hooks.parent.mkdir(parents=True, exist_ok=True)
        hooks_body = json.dumps({"personal-hook": {"Stop": []}}, indent=2) + "\n"
        hooks.write_text(hooks_body, encoding="utf-8")
        return [(skill, skill_body), (hooks, hooks_body)]

    def cli_args(self, scope: str = "project", *platforms: str) -> list[str]:
        selected = platforms or ("antigravity",)
        args: list[str] = []
        if scope == "project":
            args.extend(["--root", str(self.project)])
        args.extend(["--scope", scope])
        for platform in selected:
            args.extend(["--platform", platform])
        args.append("--json")
        return args


@pytest.fixture
def antigravity_env(tmp_path, monkeypatch) -> AntigravityTestEnv:
    """Provide isolated project, home, and Harness receipt directories for Antigravity tests."""
    project = tmp_path / "project"
    project.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "state"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: home))
    return AntigravityTestEnv(project=project, home=home, state=state)


@pytest.fixture
def loaded_subagents_integration(monkeypatch):
    """Launch/protocol tests isolate prerequisites, covered in test_subagents_reply_support."""
    from subagents_runtime import reply_support

    monkeypatch.setattr(reply_support, "available", lambda *_: True)


@pytest.fixture(autouse=True)
def forget_cached_host_products():
    """Keep one test's host inventory from answering another test's probe."""
    host_actions.forget_host_products()
    yield
    host_actions.forget_host_products()


@pytest.fixture(autouse=True)
def fake_pi_packages(monkeypatch, tmp_path):
    """Unit tests isolate Pi/npm processes; real lifecycle coverage lives in E2E."""
    calls = []

    def run(operation, source, scope_root, is_user):
        calls.append((operation, source, scope_root, is_user))
        name, archive = source.removeprefix("npm:").split("@file:", 1)
        platform = scope_root if is_user else scope_root / ".pi"
        destination = platform / "npm/node_modules" / name
        assert destination.resolve().is_relative_to(tmp_path.resolve())
        if destination.exists():
            shutil.rmtree(destination)
        settings_path = platform / "settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8-sig")) if settings_path.is_file() else {}
        packages = settings.setdefault("packages", [])
        if operation == "install":
            with tarfile.open(archive, "r:gz") as tar:
                for member in tar.getmembers():
                    path = destination / member.name.removeprefix("package/")
                    assert path.resolve().is_relative_to(destination.resolve())
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as content:
                        path.write_bytes(content.read())
            if source not in [entry.get("source") if isinstance(entry, dict) else entry for entry in packages]:
                packages.append(source)
        else:
            settings["packages"] = [entry for entry in packages
                                    if (entry.get("source") if isinstance(entry, dict) else entry) != source]
            if not settings["packages"]:
                del settings["packages"]
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(settings), encoding="utf-8")

    monkeypatch.setattr(pi_packages, "run", run)
    return calls
