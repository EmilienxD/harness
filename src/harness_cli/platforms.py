"""Platform adapters for Claude Code, ChatGPT, Pi, and Antigravity install layouts.

The rest of the installer deals in logical destination roots and native JSON
fragments.  This module is the only place that knows where a platform stores
those things or which placeholders it supports.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from harness_cli import settings_merge


class Platform(str, Enum):
    CLAUDE = "claude"
    CHATGPT = "chatgpt"
    PI = "pi"
    ANTIGRAVITY = "antigravity"

    @classmethod
    def parse(cls, value: "Platform | str") -> "Platform":
        if isinstance(value, cls):
            return value
        try:
            return cls(value)
        except ValueError as exc:
            raise ValueError(f"unknown platform '{value}'") from exc


DESTINATION_ROOTS = frozenset({"platform", "skills", "hooks", "workspace", "extensions", "support"})
AVAILABLE_PLATFORMS = tuple(Platform)
DEFAULT_PLATFORMS = (Platform.CLAUDE, Platform.CHATGPT)


@dataclass(frozen=True)
class PlatformAdapter:
    platform: Platform
    product_name: str
    project_platform_dir: str
    user_platform_dir: str
    project_skills_dir: str
    user_skills_dir: str
    config_name: str
    supports_local_config: bool
    restart_guidance: str

    def user_scope_root(self) -> Path:
        return Path.home().resolve()

    def destination_boundary(self, scope_root: Path, is_user: bool, root: str) -> Path:
        return scope_root

    def platform_root(self, scope_root: Path, is_user: bool) -> Path:
        return scope_root / (self.user_platform_dir if is_user else self.project_platform_dir)

    def destination_root(self, scope_root: Path, is_user: bool, root: str) -> Path:
        if root == "workspace":
            return scope_root
        if root == "platform":
            return self.platform_root(scope_root, is_user)
        if root == "skills":
            return scope_root / (self.user_skills_dir if is_user else self.project_skills_dir)
        if root == "hooks":
            return self.platform_root(scope_root, is_user) / "hooks"
        raise ValueError(f"unknown destination root '{root}'")

    def config_path(self, scope_root: Path, is_user: bool, local: bool) -> Path:
        if local and not self.supports_local_config:
            raise ValueError(f"--local is not supported for the {self.product_name} target")
        name = "settings.local.json" if local else self.config_name
        return self.platform_root(scope_root, is_user) / name

    def gitignore_pattern(self, entry: str, is_user: bool) -> str:
        if is_user:
            return entry
        return f"{self.project_platform_dir}/{entry}"

    def placeholders(self, scope_root: Path, is_user: bool) -> dict[str, str]:
        platform_root = self.platform_root(scope_root, is_user).as_posix()
        skills_root = self.destination_root(scope_root, is_user, "skills").as_posix()
        hooks_root = self.destination_root(scope_root, is_user, "hooks").as_posix()
        return {
            "${PLATFORM_DIR}": platform_root,
            "${SKILLS_DIR}": skills_root,
            "${HOOKS_DIR}": hooks_root,
        }

    def prepare_config(self, base: dict, fragment: dict) -> dict:
        return copy.deepcopy(base)

    def merge_config(self, base: dict, fragment: dict) -> dict:
        return settings_merge.merge(base, fragment)

    def unmerge_config(self, base: dict, fragment: dict) -> dict:
        return settings_merge.unmerge(base, fragment)


class ClaudeAdapter(PlatformAdapter):
    def placeholders(self, scope_root: Path, is_user: bool) -> dict[str, str]:
        values = super().placeholders(scope_root, is_user)
        claude_dir = (
            self.platform_root(scope_root, is_user).as_posix()
            if is_user
            else "${CLAUDE_PROJECT_DIR}/.claude"
        )
        values["${CLAUDE_DIR}"] = claude_dir
        # Generic placeholders should retain Claude's relocatable project form.
        if not is_user:
            values["${PLATFORM_DIR}"] = claude_dir
            values["${SKILLS_DIR}"] = f"{claude_dir}/skills"
            values["${HOOKS_DIR}"] = f"{claude_dir}/hooks"
        return values

class ChatGPTAdapter(PlatformAdapter):
    """Native ChatGPT layout.

    Project hook commands use the repo-relative ``.codex/hooks`` path.  Apart
    from avoiding platform-specific quoting in ChatGPT's single-string command
    field, this keeps a checkout relocatable.  User installs remain absolute:
    their hooks live outside the current project.
    """

    def placeholders(self, scope_root: Path, is_user: bool) -> dict[str, str]:
        values = super().placeholders(scope_root, is_user)
        if not is_user:
            values["${HOOKS_DIR}"] = f"{self.project_platform_dir}/hooks"
        values["${CHATGPT_CONFIG_DIR}"] = values["${PLATFORM_DIR}"]
        return values


class PiAdapter(PlatformAdapter):
    """Pi-owned skills; user receipt identity follows the effective agent directory."""

    def user_scope_root(self) -> Path:
        configured = os.environ.get("PI_CODING_AGENT_DIR")
        return (Path(configured).expanduser() if configured else Path.home() / ".pi" / "agent").resolve()

    def destination_boundary(self, scope_root: Path, is_user: bool, root: str) -> Path:
        if is_user and root == "workspace":
            return Path.home().resolve()
        return super().destination_boundary(scope_root, is_user, root)

    def destination_root(self, scope_root: Path, is_user: bool, root: str) -> Path:
        if is_user and root == "workspace":
            return Path.home().resolve()
        if root == "hooks":
            raise ValueError("Pi does not support the hooks destination; use extensions or support")
        if root == "extensions":
            return self.platform_root(scope_root, is_user) / "extensions"
        if root == "support":
            return self.platform_root(scope_root, is_user) / "harness"
        return super().destination_root(scope_root, is_user, root)

    def placeholders(self, scope_root: Path, is_user: bool) -> dict[str, str]:
        return {
            "${PLATFORM_DIR}": self.platform_root(scope_root, is_user).as_posix(),
            "${SKILLS_DIR}": self.destination_root(scope_root, is_user, "skills").as_posix(),
            "${SUPPORT_DIR}": self.destination_root(scope_root, is_user, "support").as_posix(),
        }

    def prepare_config(self, base: dict, fragment: dict) -> dict:
        if set(fragment) - {"packages"}:
            raise ValueError("Pi configuration fragments support only native packages")
        if "packages" in fragment and (
            not isinstance(fragment["packages"], list)
            or not all(isinstance(entry, (str, dict)) for entry in fragment["packages"])
        ):
            raise ValueError("Pi packages must be a list of package sources")
        return super().prepare_config(base, fragment)

    @staticmethod
    def _package_source(entry: object) -> str | None:
        value = entry.get("source") if isinstance(entry, dict) else entry
        return value if isinstance(value, str) else None

    def merge_config(self, base: dict, fragment: dict) -> dict:
        self.prepare_config(base, fragment)
        fragment = copy.deepcopy(fragment)
        existing = base.get("packages", [])
        if not isinstance(existing, list):
            raise ValueError("Pi packages must be a list of package sources")
        configured_sources = {
            self._package_source(entry) for entry in existing
        }
        if "packages" in fragment:
            for entry in fragment["packages"]:
                source = self._package_source(entry)
                if source and source.startswith("npm:harness-pi-"):
                    identity = source.split("@", 1)[0]
                    if any(
                        other and other != source and other.split("@", 1)[0] == identity
                        for other in configured_sources
                    ):
                        raise ValueError(f"Pi package {identity} is already configured with another source")
            fragment["packages"] = [
                entry for entry in fragment["packages"]
                if self._package_source(entry) not in configured_sources
            ]
            if not fragment["packages"]:
                del fragment["packages"]
        return settings_merge.merge(base, fragment)

    def unmerge_config(self, base: dict, fragment: dict) -> dict:
        fragment = copy.deepcopy(fragment)
        if "packages" in fragment:
            owned = {self._package_source(entry) for entry in fragment["packages"]}
            # pi config can turn an owned source string into an object with
            # resource filters. Its source still belongs to the same receipt.
            fragment["packages"] = [
                entry for entry in base.get("packages", [])
                if self._package_source(entry) in owned
            ]
        return settings_merge.unmerge(base, fragment)


class AntigravityAdapter(PlatformAdapter):
    """Native Antigravity layout.

    Project skills share ``.agents/skills`` with Codex; personal skills live
    under ``~/.gemini/config/skills``. Hook configuration (for hook packages
    when supported) uses ``.agents/hooks.json`` and ``~/.gemini/config/hooks.json``.
    """

    def placeholders(self, scope_root: Path, is_user: bool) -> dict[str, str]:
        values = super().placeholders(scope_root, is_user)
        # Antigravity resolves relative hook command paths against the directory
        # containing hooks.json (.agents/ for project, ~/.gemini/config/ for user).
        # Keeping this relative avoids Windows cmd.exe dual-quote pitfalls and
        # keeps project checkouts relocatable.
        values["${HOOKS_DIR}"] = "hooks"
        return values


ADAPTERS: dict[Platform, PlatformAdapter] = {
    Platform.CLAUDE: ClaudeAdapter(
        platform=Platform.CLAUDE,
        product_name="Claude Code",
        project_platform_dir=".claude",
        user_platform_dir=".claude",
        project_skills_dir=".claude/skills",
        user_skills_dir=".claude/skills",
        config_name="settings.json",
        supports_local_config=True,
        restart_guidance="Restart Claude Code (or run /doctor) to pick up the changes.",
    ),
    Platform.CHATGPT: ChatGPTAdapter(
        platform=Platform.CHATGPT,
        product_name="ChatGPT",
        project_platform_dir=".codex",
        user_platform_dir=".codex",
        project_skills_dir=".agents/skills",
        user_skills_dir=".agents/skills",
        config_name="hooks.json",
        supports_local_config=False,
        restart_guidance="Restart ChatGPT to pick up the changes and review any new hook definitions.",
    ),
    Platform.PI: PiAdapter(
        platform=Platform.PI,
        product_name="Pi",
        project_platform_dir=".pi",
        user_platform_dir="",
        project_skills_dir=".pi/skills",
        user_skills_dir="skills",
        config_name="settings.json",
        supports_local_config=False,
        restart_guidance="Run /reload in Pi (or restart it) and approve the project's resources when prompted.",
    ),
    Platform.ANTIGRAVITY: AntigravityAdapter(
        platform=Platform.ANTIGRAVITY,
        product_name="Antigravity",
        project_platform_dir=".agents",
        user_platform_dir=".gemini/config",
        project_skills_dir=".agents/skills",
        user_skills_dir=".gemini/config/skills",
        config_name="hooks.json",
        supports_local_config=False,
        restart_guidance="Start a new Antigravity session to pick up the changes.",
    ),
}


def get_adapter(platform: Platform | str = Platform.CLAUDE) -> PlatformAdapter:
    return ADAPTERS[Platform.parse(platform)]
