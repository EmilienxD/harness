
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import tempfile
from copy import deepcopy
from dataclasses import dataclass, replace
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from harness_cli import gitignore, pi_packages, settings_merge, upstream_skills
from harness_cli.catalogue import CatalogueError, ResolvedPackage, compare_versions, resolve_dependencies, satisfies
from harness_cli.host_actions import HostActionError, PreparedAction, apply as apply_host_action
from harness_cli.host_actions import prepare as prepare_host_action
from harness_cli.host_actions import describe as describe_host_action
from harness_cli.host_actions import is_installed as host_action_is_installed
from harness_cli.host_actions import is_current as host_action_is_current
from harness_cli.host_actions import uninstall as uninstall_host_action, uv_tool_environment
from harness_cli.manifest import ExpandedFile, HostAction, PackageDependency, PlatformSupport, SupportStatus, Tool
from harness_cli.platforms import Platform, PlatformAdapter, get_adapter
from harness_cli.receipts import ReceiptStore, package_ownership


class InstallError(Exception):
    pass


class UnownedFileError(InstallError):

    def __init__(self, paths: Sequence[Path]):
        self.paths = tuple(paths)
        listed = ", ".join(str(path) for path in self.paths)
        noun = "file" if len(self.paths) == 1 else "files"
        super().__init__(f"refusing to overwrite unowned {noun} {listed}")


class UnownedHostProductError(InstallError):

    def __init__(self, products: Sequence[str]):
        self.products = tuple(products)
        listed = ", ".join(self.products)
        noun = "product" if len(self.products) == 1 else "products"
        super().__init__(f"refusing to take over unowned host {noun} {listed}")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_path(path: Path | str) -> str:
    return os.path.normcase(str(Path(path).resolve()))


@dataclass(frozen=True)
class Target:
    scope_root: Path
    adapter: PlatformAdapter
    is_user: bool = False

    @classmethod
    def for_project(cls, root: Path, platform: Platform | str = Platform.CLAUDE) -> "Target":
        return cls(root.resolve(), get_adapter(platform))

    @classmethod
    def for_user(cls, platform: Platform | str = Platform.CLAUDE) -> "Target":
        adapter = get_adapter(platform)
        return cls(adapter.user_scope_root(), adapter, True)

    @property
    def platform(self) -> Platform:
        return self.adapter.platform

    def installation(self, store: ReceiptStore, *, create: bool = False) -> dict[str, Any]:
        if self.platform in (Platform.PI, Platform.ANTIGRAVITY) and self.is_user:
            return store.installation(self.scope_root, self.platform.value, create, scope="user")
        return store.installation(self.scope_root, self.platform.value, create)

    @property
    def install_root(self) -> Path:
        return self.adapter.platform_root(self.scope_root, self.is_user)

    @property
    def settings_path(self) -> Path:
        return self.adapter.config_path(self.scope_root, self.is_user, False)

    @property
    def companion_settings_path(self) -> Path | None:
        return self.adapter.companion_config_path(self.scope_root, self.is_user)

    @property
    def gitignore_path(self) -> Path:
        return self.install_root / ".gitignore" if self.is_user else self.scope_root / ".gitignore"

    def destination_path(self, root: str, dest: str) -> Path:
        destination_root = self.adapter.destination_root(self.scope_root, self.is_user, root)
        boundary = self.adapter.destination_boundary(self.scope_root, self.is_user, root)
        if destination_root != boundary and boundary not in destination_root.parents:
            raise InstallError(f"destination root escapes its declared boundary: {destination_root}")
        current = destination_root
        while current != boundary:
            if current.is_symlink():
                raise InstallError(f"refusing to install through symlinked directory {current}")
            current = current.parent
        path = destination_root / dest
        resolved_root = destination_root.resolve()
        resolved_path = path.resolve(strict=False)
        if resolved_path != resolved_root and resolved_root not in resolved_path.parents:
            raise InstallError(f"destination escapes installation root: {path}")
        current = path
        while current != destination_root:
            if current.is_symlink():
                raise InstallError(f"refusing to install through symlink {current}")
            current = current.parent
        return path

    def _read_json_config(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise InstallError(f"{path} is not valid JSON: {exc}") from exc
        if not isinstance(value, dict):
            raise InstallError(f"{path} must contain a JSON object")
        return value

    def read_settings(self) -> dict[str, Any]:
        return self._read_json_config(self.settings_path)

    def read_companion_settings(self) -> dict[str, Any]:
        if self.companion_settings_path is None:
            return {}
        return self._read_json_config(self.companion_settings_path)


def _python_command() -> tuple[str, list[str]]:
    override = os.environ.get("HARNESS_PYTHON")
    if override is not None:
        candidates = [("HARNESS_PYTHON", override, [])]
    elif os.name == "nt":
        candidates = [("python", "python", []), ("py -3", "py", ["-3"])]
    else:
        candidates = [("python3", "python3", []), ("python", "python", [])]

    probe = (
        "import json, sys; "
        "print(json.dumps({'version': list(sys.version_info[:2]), "
        "'executable': sys.executable, 'venv': sys.prefix != sys.base_prefix}))"
    )
    failures = []
    for label, name, args in candidates:
        executable = name if Path(name).is_file() else shutil.which(name)
        if not executable:
            failures.append(f"{label}: executable not found")
            continue
        try:
            result = subprocess.run(
                [executable, *args, "-I", "-c", probe],
                capture_output=True, text=True, timeout=10,
            )
            data = json.loads(result.stdout) if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("executable"), str):
            failures.append(f"{label}: could not run Python probe")
            continue
        if data.get("version", [0, 0]) < [3, 11]:
            failures.append(f"{label}: Python 3.11+ is required")
            continue
        if data.get("venv"):
            failures.append(f"{label}: virtual environment interpreters are not persistent")
            continue
        resolved = Path(data["executable"])
        if not resolved.is_absolute() or not resolved.is_file():
            failures.append(f"{label}: Python reported an invalid executable path")
            continue
        return str(resolved.resolve()), []
    if override is not None:
        raise InstallError("invalid HARNESS_PYTHON: " + "; ".join(failures))
    raise InstallError("no persistent Python 3.11+ interpreter found (" + "; ".join(failures) + ")")


def _substitute(value: Any, target: Target, python: tuple[str, list[str]] | None = None) -> Any:
    if isinstance(value, str):
        for placeholder, replacement in target.adapter.placeholders(target.scope_root, target.is_user).items():
            value = value.replace(placeholder, replacement)
        if "${PYTHON}" in value:
            if python is None:
                raise InstallError("this package requires Python 3.11+")
            command = [python[0], *python[1]]
            if target.platform in (Platform.CHATGPT, Platform.GROK) and os.name == "nt":
                launcher = Path(python[0]).as_posix()
                if any(char.isspace() for char in launcher):
                    product = "Codex" if target.platform is Platform.CHATGPT else target.adapter.product_name
                    raise InstallError(
                        f"{product} hooks require a Python path without spaces on Windows: {launcher}"
                    )
            else:
                launcher = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
            value = value.replace("${PYTHON}", launcher)
        return value
    if isinstance(value, list):
        return [_substitute(item, target, python) for item in value]
    if isinstance(value, dict):
        if value.get("type") == "command" and value.get("command") == "${PYTHON}":
            if python is None:
                raise InstallError("this package requires Python 3.11+")
            return {
                **{key: _substitute(item, target, python) for key, item in value.items() if key not in {"command", "args"}},
                "command": python[0],
                "args": [*python[1], *[_substitute(item, target, python) for item in value.get("args", [])]],
            }
        return {key: _substitute(item, target, python) for key, item in value.items()}
    return value


def _write_json(path: Path, value: dict[str, Any], style: bytes | None = None) -> None:
    if path.is_symlink():
        raise InstallError(f"refusing to replace symlink {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = style if style is not None else path.read_bytes() if path.is_file() else b""
    newline = "\r\n" if b"\r\n" in previous else "\n"
    encoding = "utf-8-sig" if previous.startswith(b"\xef\xbb\xbf") else "utf-8"
    temporary = path.with_name(f".{path.name}.harness-{os.getpid()}-{next(tempfile._get_candidate_names())}")
    try:
        temporary.write_bytes(settings_merge.dumps(value).replace("\n", newline).encode(encoding))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _copy_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.name}.harness-{os.getpid()}-{next(tempfile._get_candidate_names())}"
    )
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _make_executable(path: Path) -> None:
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _prepare_actions(actions: list[HostAction]) -> list[PreparedAction]:
    prepared: list[PreparedAction] = []
    try:
        for action in actions:
            prepared.append(prepare_host_action(action))
        return prepared
    except Exception:
        for action in prepared:
            action.cleanup()
        raise


def _prepare_rollback_actions(actions: list[HostAction]) -> list[PreparedAction | None]:
    prepared: list[PreparedAction | None] = []
    for action in actions:
        try:
            prepared.append(prepare_host_action(action))
        except (OSError, HostActionError):
            prepared.append(None)
    return prepared


@dataclass(frozen=True)
class Change:
    action: str
    package: str
    reason: str = ""


@dataclass(frozen=True)
class _FileSnapshot:
    path: Path
    content: bytes | None
    mode: int | None
    link_target: str | None = None


class _LocalTransaction:

    def __init__(self, paths: set[Path], store: ReceiptStore, links: set[Path] | None = None):
        self._store = store
        self._store_data = deepcopy(store.data)
        paths = {path.absolute() for path in paths | {store.path}}
        allowed_links = {path.absolute() for path in (links or set())}
        for path in paths:
            current = path
            while True:
                if current.is_symlink() and current not in allowed_links:
                    raise OSError(f"refusing to snapshot symlinked path {current}")
                if current.parent == current:
                    break
                current = current.parent
        self._files = [
            _FileSnapshot(
                path,
                path.read_bytes() if path.is_file() and not path.is_symlink()
                and not any(parent.is_symlink() for parent in path.parents) else None,
                stat.S_IMODE(path.stat().st_mode) if path.is_file() and not path.is_symlink()
                and not any(parent.is_symlink() for parent in path.parents) else None,
                os.readlink(path) if path.is_symlink() else None,
            )
            for path in sorted(paths, key=lambda item: str(item))
        ]
        self._missing_directories = {
            parent
            for path in paths
            for parent in path.parents
            if not parent.exists()
        }

    def rollback(self) -> None:
        errors: list[str] = []
        for snapshot in sorted(self._files, key=lambda item: len(item.path.parts), reverse=True):
            try:
                if any(parent.is_symlink() for parent in snapshot.path.parents):
                    continue
                if snapshot.path.is_symlink() or snapshot.path.is_file():
                    snapshot.path.unlink()
                elif snapshot.path.is_dir():
                    try:
                        snapshot.path.rmdir()
                    except OSError:
                        pass
            except OSError as exc:
                errors.append(str(exc))
        for snapshot in sorted(self._files, key=lambda item: len(item.path.parts)):
            try:
                if snapshot.link_target is not None:
                    snapshot.path.parent.mkdir(parents=True, exist_ok=True)
                    snapshot.path.symlink_to(snapshot.link_target, target_is_directory=True)
                    continue
                if snapshot.content is None:
                    continue
                snapshot.path.parent.mkdir(parents=True, exist_ok=True)
                snapshot.path.write_bytes(snapshot.content)
                if snapshot.mode is not None:
                    snapshot.path.chmod(snapshot.mode)
            except OSError as exc:
                errors.append(str(exc))
        for directory in sorted(self._missing_directories, key=lambda item: len(item.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass
        self._store.data = deepcopy(self._store_data)
        if errors:
            raise OSError("; ".join(errors))


def _starter_update_path(destination: Path) -> Path:
    return destination.with_name(f"{destination.stem}.harness-new{destination.suffix}")


class CatalogueInstaller:

    def __init__(
        self, available: dict[str, Tool], target: Target, store: ReceiptStore | None = None,
        skill_mode: str | None = None,
    ):
        self.available = {
            name: replace(tool, dependencies=tuple(
                dependency for dependency in tool.dependencies
                if dependency.platforms is None or target.platform in dependency.platforms
            )) for name, tool in available.items()
        }
        self.target = target
        self.store = store or ReceiptStore.load()
        if skill_mode not in (None, "copy", "symlink"):
            raise ValueError(f"invalid skill installation mode: {skill_mode}")
        receipts = target.installation(self.store).get("packages", {})
        self.skill_mode = skill_mode or (
            "symlink" if (
                any(receipt.get("skillMode") == "symlink" for receipt in receipts.values())
                or self._has_shared_skill_links()
            ) else "copy"
        )
        self.update_packages: set[str] | None = None
        self._preserved: set[str] = set()
        self._runtime_bindings: tempfile.TemporaryDirectory | None = None
        self._pi_package_directory: tempfile.TemporaryDirectory | None = None
        self._pi_payloads: dict[tuple[str, str], list[ExpandedFile]] = {}
        self._pi_caches: dict[tuple[str, str], tuple[Path, Path]] = {}
        self._upstream_staging: upstream_skills.Staging | None = None
        self.preserved_starters: list[tuple[str, Path, Path | None]] = []

    def _has_shared_skill_links(self) -> bool:
        if self.target.platform is not Platform.CLAUDE:
            return False
        scope = "user" if self.target.is_user else "project"
        names = {
            payload.dest.split("/", 1)[0]
            for tool in self.available.values()
            for payload in tool.expand(Platform.CLAUDE, scope)
            if payload.root == "skills"
        }
        names.update(
            str(action.data["skill"])
            for tool in self.available.values() for action in tool.actions
            if action.type == "upstream-skill"
        )
        return any(
            (link := self.target.scope_root / ".claude" / "skills" / name).is_symlink()
            and link.resolve() == (self.target.scope_root / ".agents" / "skills" / name).resolve()
            for name in names
        )

    def _selection_catalogue(self, requested_names: set[str]) -> dict[str, Tool]:
        self._pi_payloads.clear()
        self._pi_caches.clear()
        current = self.installation["packages"]
        retired = set(current) - set(self.available)
        self._preserved = (
            (set(current) & set(self.available)) - self.update_packages
            if self.update_packages is not None else set()
        )
        self._preserved = {
            name for name in self._preserved
            if not (
                self.target.platform is Platform.CLAUDE
                and (
                    any(payload.root == "skills" for payload in self._payloads(self.available[name]))
                    or any(action.type == "upstream-skill" for action in self.available[name].actions)
                )
                and current[name].get("skillMode", "copy") != self.skill_mode
            )
        }
        while True:
            if self.target.platform is Platform.PI:
                while True:
                    consumers = {
                        name for name in self._preserved
                        if any(
                            dependency.name not in self._preserved
                            and dependency.name in current
                            and dependency.name not in retired
                            for dependency in self.available[name].dependencies
                        )
                    }
                    if not consumers:
                        break
                    self._preserved.difference_update(consumers)
            available = dict(self.available)
            for name in self._preserved:
                receipt = current[name]
                coupled = receipt.get("coupledDependencies", [])
                available[name] = replace(
                    available[name], version=receipt["version"], files=(), actions=(), requires=(),
                    dependencies=tuple(
                        PackageDependency(
                            dependency, lifecycle="coupled" if dependency in coupled else "shared"
                        )
                        for dependency in receipt.get("dependencies", [])
                        if dependency in current
                    ),
                    platform_support={self.target.platform: PlatformSupport(SupportStatus.SUPPORTED)},
                )
            for name in retired:
                receipt = current[name]
                coupled = receipt.get("coupledDependencies", [])
                available[name] = Tool(
                    name=name,
                    version=str(receipt.get("version", "0.0.0")),
                    description="",
                    root=self.target.install_root,
                    files=(),
                    actions=(),
                    requires=(),
                    dependencies=tuple(
                        PackageDependency(
                            dependency, lifecycle="coupled" if dependency in coupled else "shared"
                        )
                        for dependency in receipt.get("dependencies", [])
                        if dependency in current
                    ),
                    platform_support={self.target.platform: PlatformSupport(SupportStatus.SUPPORTED)},
                )
            pending = list(requested_names)
            visited: set[str] = set()
            required: set[str] = set()
            while pending:
                name = pending.pop()
                if name in visited or name not in available:
                    continue
                visited.add(name)
                for dependency in available[name].dependencies:
                    tool = available.get(dependency.name)
                    if (
                        tool is not None
                        and dependency.name in self._preserved
                        and not satisfies(tool.version, dependency.constraint)
                    ):
                        required.add(dependency.name)
                    pending.append(dependency.name)
            if not required:
                pending = list(requested_names)
                visited = set()
                while pending:
                    name = pending.pop()
                    if name in visited or name not in available:
                        continue
                    visited.add(name)
                    tool = available[name]
                    pending.extend(dependency.name for dependency in tool.dependencies)
                    if any(action.type == "upstream-skill" for action in tool.actions):
                        if self._upstream_staging is None:
                            self._upstream_staging = upstream_skills.Staging()
                        try:
                            available[name] = self._upstream_staging.acquire(tool)
                        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                            raise InstallError(f"could not acquire {name}: {exc}") from exc
                self._preserved |= retired
                return available
            self._preserved.difference_update(required)

    @property
    def installation(self) -> dict[str, Any]:
        return self.target.installation(self.store, create=True)

    def _payloads(self, tool: Tool) -> list[ExpandedFile]:
        scope = "user" if self.target.is_user else "project"
        files = tool.expand(self.target.platform, scope)
        template = tool.root / "runtime.json.in"
        if any(file.source == template for file in files):
            actions = [action for action in tool.actions if action.type == "uv-tool"]
            if len(actions) != 1 or template.read_bytes().strip() != b'{"runtime": "harness"}':
                raise InstallError(f"{tool.name}: invalid runtime binding")
            if self._runtime_bindings is None:
                self._runtime_bindings = tempfile.TemporaryDirectory(prefix="harness-bindings-")
            environment = uv_tool_environment(actions[0])
            binding = Path(self._runtime_bindings.name) / f"{environment.name}.json"
            if not binding.exists():
                runtime = environment / ("Scripts/harness.exe" if os.name == "nt" else "bin/harness")
                binding.write_text(json.dumps({"runtime": str(runtime)}), encoding="utf-8")
            files = [replace(file, source=binding) if file.source == template else file for file in files]
        if self.target.platform is Platform.PI and (
            tool.pi_package or any(file.root in {"extensions", "support"} for file in files)
        ):
            key = (tool.name, tool.version)
            if key not in self._pi_payloads:
                if self._pi_package_directory is None:
                    self._pi_package_directory = tempfile.TemporaryDirectory(prefix="harness-pi-packages-")
                directory = Path(self._pi_package_directory.name) / tool.name
                dependencies = []
                for dependency in tool.dependencies:
                    selected = self.available[dependency.name]
                    receipt = self.installation["packages"].get(dependency.name, {})
                    if dependency.name in self._preserved and receipt.get("piPackage"):
                        archive = Path(receipt["piPackage"].split("@file:", 1)[1])
                    else:
                        self._payloads(selected)
                        cached = self._pi_caches.get((selected.name, selected.version))
                        if cached is None:
                            continue
                        archive = cached[0]
                    dependencies.extend(pi_packages.support_files(archive, directory / "dependencies" / selected.name))
                self._pi_payloads[key] = pi_packages.payloads(tool, files, directory, dependencies)
                archive = directory / "package.tgz"
                self._pi_caches[key] = (archive, pi_packages.cache_path(archive, self.store.path))
            files = self._pi_payloads[key]
        return files

    def _pi_source(self, tool: Tool) -> str | None:
        self._payloads(tool)
        cache = self._pi_caches.get((tool.name, tool.version))
        return pi_packages.source(tool, cache[1]) if cache else None

    def _fragment(self, tool: Tool, pi_package: dict | None = None) -> dict:
        fragment = tool.fragment_for(self.target.platform)
        if self.target.platform is Platform.PI and (source := self._pi_source(tool)):
            entry = {**pi_package, "source": source} if pi_package else source
            return settings_merge.merge(fragment, {"packages": [entry]})
        return fragment

    def _companion_fragment(self, tool: Tool) -> dict:
        return tool.companion_fragment_for(self.target.platform)

    def _prune_empty_parents(self, path: Path) -> None:
        current = path.parent
        while current != self.target.scope_root and self.target.scope_root in current.parents:
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent

    def _skill_links(self, tool: Tool) -> dict[Path, Path]:
        if self.target.platform is not Platform.CLAUDE or self.skill_mode != "symlink":
            return {}
        names = {
            payload.dest.split("/", 1)[0]
            for payload in self._payloads(tool)
            if payload.root == "skills"
        }
        links = {
            self.target.scope_root / ".claude" / "skills" / name:
            self.target.scope_root / ".agents" / "skills" / name
            for name in names
        }
        for link in links:
            current = link.parent
            while current != self.target.scope_root:
                if current.is_symlink():
                    raise InstallError(f"refusing to install through symlinked directory {current}")
                current = current.parent
        return links

    def _destination(self, payload: ExpandedFile) -> Path:
        if payload.root != "skills" or self.target.platform is not Platform.CLAUDE:
            return self.target.destination_path(payload.root, payload.dest)
        if self.skill_mode == "symlink":
            codex = Target(self.target.scope_root, get_adapter(Platform.CHATGPT), self.target.is_user)
            return codex.destination_path("skills", payload.dest)
        link, _, rest = payload.dest.partition("/")
        link_path = self.target.scope_root / ".claude" / "skills" / link
        if link_path.is_symlink():
            for receipt in self.installation["packages"].values():
                for record in receipt.get("links", []):
                    if (
                        record.get("path") == str(link_path.absolute())
                        and link_path.resolve() == Path(record["target"]).resolve()
                    ):
                        if not record.get("owned", True):
                            raise InstallError(f"refusing to replace unowned skill symlink {link_path}")
                        return link_path / rest
        return self.target.destination_path(payload.root, payload.dest)

    def explicit_packages(self) -> set[str]:
        return {
            name
            for name, receipt in self.installation["packages"].items()
            if package_ownership(receipt) in {"selected", "retained"}
        }

    def _owned_in_another_installation(self, name: str) -> bool:
        current = self.installation
        return any(
            installation is not current and name in installation.get("packages", {})
            for installation in self.store.data["installations"].values()
        )

    def _peer_file_owner(self, path: str) -> tuple[dict[str, Any], str, str] | None:
        canonical = _canonical_path(path)
        current = self.installation
        for installation in self.store.data["installations"].values():
            if installation is current:
                continue
            for package_name, receipt in installation.get("packages", {}).items():
                for record in receipt.get("files", []):
                    if record.get("owned") and _canonical_path(record["path"]) == canonical:
                        return record, package_name, str(receipt.get("version", "0.0.0"))
        return None

    def _owned_file_in_another_installation(self, path: str) -> dict[str, Any] | None:
        owner = self._peer_file_owner(path)
        return owner[0] if owner is not None else None

    def _file_owned_in_another_installation(self, path: str) -> bool:
        return self._owned_file_in_another_installation(path) is not None

    def _record_shared_digest(self, name: str, path: Path, digest: str) -> None:
        canonical = _canonical_path(path)
        current = self.installation
        for installation in self.store.data["installations"].values():
            if installation is current:
                continue
            receipt = installation.get("packages", {}).get(name)
            if receipt is None:
                continue
            for record in receipt.get("files", []):
                if record.get("owned") and _canonical_path(record["path"]) == canonical:
                    record["digest"] = digest

    def _ignore_locations(self, tool: Tool) -> dict[Path, list[str]]:
        locations: dict[Path, list[str]] = {}
        if tool.gitignore:
            locations[self.target.install_root / ".gitignore"] = list(tool.gitignore)
        if not self.target.is_user:
            for entry in tool.workspace_gitignore:
                relative = Path(entry)
                if entry.endswith("/") or any(
                    character in str(relative.parent) for character in "*?[]"
                ):
                    locations.setdefault(self.target.scope_root / ".gitignore", []).append(entry)
                else:
                    path = self.target.scope_root / relative.parent / ".gitignore"
                    locations.setdefault(path, []).append(relative.name)
        return locations

    def _receipt_ignores(self, receipt: dict[str, Any]) -> list[tuple[Path, str, list[str]]]:
        ignores = [
            (Path(record["path"]), record["block"], record["patterns"])
            for record in receipt.get("gitignoreFiles", [])
        ]
        block = receipt.get("gitignoreBlock")
        if isinstance(block, str):
            ignores.append((self.target.gitignore_path, block, receipt.get("gitignorePatterns", [])))
        return ignores

    def _gitignore_peers(self, name: str, path: Path, removed: set[str]) -> list[tuple[str, list[str]]]:
        if not removed:
            return []
        installations = [self.installation]
        if not self.target.is_user:
            root = str(self.target.scope_root.resolve())
            installations.extend(
                installation
                for installation in self.store.data["installations"].values()
                if installation is not self.installation and installation.get("scopeRoot") == root
            )
        return [
            (block, patterns)
            for installation in installations
            for package, receipt in installation["packages"].items()
            if not (installation is self.installation and package == name)
            for peer_path, block, patterns in self._receipt_ignores(receipt)
            if peer_path == path and removed & set(patterns)
        ]

    def _validate_receipt_paths(self, packages: dict[str, Any]) -> None:
        root = self.target.scope_root.resolve()
        for package, receipt in packages.items():
            workspace_paths = set()
            if self.target.platform is Platform.PI and self.target.is_user:
                tool = self.available.get(package)
                if tool is not None:
                    workspace_paths = {
                        self.target.destination_path(file.root, file.dest).absolute()
                        for file in tool.expand(Platform.PI, "user")
                        if file.root == "workspace"
                    }
            native = receipt.get("piPackage") if self.target.platform is Platform.PI else None
            if native and (not isinstance(native, str) or not native.startswith(f"npm:harness-pi-{package}@file:")):
                raise InstallError(f"invalid Pi package source in receipt for {package}")
            for record in [*receipt.get("files", []), *receipt.get("gitignoreFiles", []), *receipt.get("links", [])]:
                path = Path(record["path"])
                try:
                    resolved = path.resolve(strict=False)
                except OSError as exc:
                    raise InstallError(f"cannot resolve receipt path for {package}: {path}") from exc
                absolute = path.absolute()
                shared_workspace = absolute in workspace_paths and resolved == absolute
                if not shared_workspace and (
                    (absolute != root and root not in absolute.parents)
                    or (resolved != root and root not in resolved.parents)
                ):
                    raise InstallError(f"receipt path for {package} escapes target root: {path}")
            for record in receipt.get("links", []):
                target = Path(record["target"])
                resolved = target.resolve(strict=False)
                if resolved != root and root not in resolved.parents:
                    raise InstallError(f"receipt link target for {package} escapes target root: {target}")

    @staticmethod
    def _removal_order(packages: dict[str, Any], desired: set[str]) -> list[str]:
        remaining = {name for name in packages if name not in desired}
        order: list[str] = []
        while remaining:
            removable = sorted(
                name
                for name in remaining
                if not any(
                    name in packages[other].get("dependencies", [])
                    for other in remaining
                    if other != name
                )
            )
            if not removable:
                raise InstallError("installed receipt graph contains a dependency cycle")
            order.extend(removable)
            remaining.difference_update(removable)
        return order

    def plan(self, requested_names: set[str]) -> tuple[list[ResolvedPackage], list[Change]]:
        current = self.installation["packages"]
        missing = sorted(requested_names - self.available.keys() - current.keys())
        if missing:
            raise InstallError(f"unknown catalogue package(s): {', '.join(missing)}")
        try:
            available = self._selection_catalogue(requested_names)
            resolved = resolve_dependencies([available[name] for name in sorted(requested_names)], available)
        except CatalogueError as exc:
            raise InstallError(str(exc)) from exc
        desired = {item.tool.name: item for item in resolved}
        current = self.installation["packages"]
        self._validate_receipt_paths(current)
        retained = {
            name
            for name in requested_names
            if name in current and package_ownership(current[name]) == "retained"
        }
        newly_retained: set[str] = set()
        removal_candidates = self._removal_order(current, set(desired))

        def is_coupled(parent: str, dependency: str) -> bool:
            recorded = current[parent].get("coupledDependencies")
            if isinstance(recorded, list):
                return dependency in recorded
            tool = self.available.get(parent)
            return bool(
                tool
                and any(
                    item.name == dependency and item.lifecycle == "coupled"
                    for item in tool.dependencies
                )
            )

        for name in removal_candidates:
            receipt = current[name]
            if name in desired or package_ownership(receipt) != "dependency" or name not in self.available:
                continue
            parents = [
                parent
                for parent, parent_receipt in current.items()
                if name in parent_receipt.get("dependencies", [])
            ]
            if not parents or any(not is_coupled(parent, name) for parent in parents):
                newly_retained.add(name)
                retained.add(name)
            if name in newly_retained:
                resolved = resolve_dependencies(
                    [available[name] for name in sorted(requested_names | retained)],
                    available,
                )
                desired = {item.tool.name: item for item in resolved}
        resolved = [
            replace(
                item,
                ownership=(
                    "retained"
                    if item.tool.name in retained
                    else "selected"
                    if item.tool.name in requested_names
                    else "dependency"
                ),
            )
            for item in resolved
        ]
        desired = {item.tool.name: item for item in resolved}
        for item in resolved:
            support = item.tool.support_for(self.target.platform)
            if support.status is not SupportStatus.SUPPORTED:
                raise InstallError(
                    f"{item.tool.name} is {support.status.value} for {self.target.adapter.product_name}"
                )
        changes = [Change("retain", name) for name in sorted(newly_retained)]
        changes.extend(Change("remove", name) for name in self._removal_order(current, set(desired)))
        for item in resolved:
            receipt = current.get(item.tool.name)
            if receipt is None:
                changes.append(Change("install", item.tool.name, "selected" if item.explicit else "dependency"))
            elif receipt.get("version") != item.tool.version:
                changes.append(Change("upgrade", item.tool.name, f"{receipt.get('version')} -> {item.tool.version}"))
            elif (
                self.target.platform is Platform.CLAUDE
                and any(payload.root == "skills" for payload in self._payloads(item.tool))
                and receipt.get("skillMode", "copy") != self.skill_mode
            ):
                changes.append(Change("update", item.tool.name, "skill installation mode changed"))
            elif (
                package_ownership(receipt) != item.ownership
                and item.tool.name not in newly_retained
            ):
                changes.append(Change("ownership", item.tool.name, item.ownership))
            elif item.tool.name in self._preserved:
                continue
            elif self.target.platform is Platform.PI and receipt.get("piPackage") != self._pi_source(item.tool):
                changes.append(Change("update", item.tool.name, "Pi package contents changed"))
            elif any(
                not record.get("updateCopy")
                and record.get("owned")
                and not Path(record["path"]).is_file()
                for record in receipt.get("files", [])
            ):
                changes.append(Change("update", item.tool.name, "missing installed files"))
            elif any(
                not Path(record["path"]).is_symlink()
                or Path(record["path"]).resolve() != Path(record["target"]).resolve()
                for record in receipt.get("links", [])
            ):
                changes.append(Change("update", item.tool.name, "missing skill links"))
            elif self._missing_host_actions(item.tool):
                changes.append(Change("update", item.tool.name, "missing or outdated host product"))
        return resolved, changes

    def _missing_host_actions(self, tool: Tool) -> list[HostAction]:
        return [
            action for action in tool.actions
            if not host_action_is_installed(action) or not host_action_is_current(action)
            or (
                action.type == "vscode-extension" and action.data.get("source")
                and not any(
                    {"type": action.type, **action.data} in installation.get("packages", {}).get(tool.name, {}).get("actions", [])
                    for installation in self.store.data["installations"].values()
                )
            )
        ]

    def _local_paths(self, resolved: list[ResolvedPackage]) -> set[Path]:
        packages = self.installation["packages"]
        paths = {self.target.settings_path}
        if self.target.companion_settings_path is not None:
            paths.add(self.target.companion_settings_path)
        if any(isinstance(receipt.get("gitignoreBlock"), str) for receipt in packages.values()):
            paths.add(self.target.gitignore_path)
        paths.update(
            Path(record["path"])
            for receipt in packages.values()
            for record in receipt.get("gitignoreFiles", [])
        )
        paths.update(
            path
            for item in resolved
            for path in self._ignore_locations(item.tool)
        )
        paths.update(
            Path(record["path"])
            for receipt in packages.values()
            for record in receipt.get("files", [])
        )
        paths.update(
            Path(record["path"])
            for receipt in packages.values()
            for record in receipt.get("links", [])
        )
        paths.update(
            self._destination(payload)
            for item in resolved
            for payload in self._payloads(item.tool)
        )
        paths.update(
            _starter_update_path(self._destination(payload))
            for item in resolved
            for payload in self._payloads(item.tool)
            if payload.starter
        )
        paths.update(link for item in resolved for link in self._skill_links(item.tool))
        paths.update(cache for _archive, cache in self._pi_caches.values())
        if self.target.platform is Platform.PI:
            paths.update(pi_packages.npm_metadata_paths(self.target.install_root))
            paths.update(path for path in (self.target.install_root / "npm").rglob("*") if path.is_file())
        return paths

    def _local_links(self, resolved: list[ResolvedPackage]) -> set[Path]:
        links = {
            Path(record["path"])
            for receipt in self.installation["packages"].values()
            for record in receipt.get("links", [])
        }
        links.update(link for item in resolved for link in self._skill_links(item.tool))
        return links

    def conflicts(self, requested_names: set[str]) -> list[Path]:

        resolved, _ = self.plan(requested_names)
        return self._audit_destinations(resolved, set())

    def unowned_host_products(self, requested_names: set[str]) -> dict[str, list[str]]:

        resolved, _ = self.plan(requested_names)
        return self._audit_host_products(resolved, set())

    def _audit_host_products(
        self, resolved: list[ResolvedPackage], adopted: set[str]
    ) -> dict[str, list[str]]:
        packages = self.installation["packages"]
        found: dict[str, list[str]] = {}
        for item in resolved:
            if (
                item.tool.name in adopted
                or packages.get(item.tool.name) is not None
                or self._owned_in_another_installation(item.tool.name)
            ):
                continue
            present = [
                describe_host_action(action)
                for action in item.tool.actions
                if host_action_is_installed(action)
            ]
            if present:
                found[item.tool.name] = present
        return found

    def _audit_destinations(self, resolved: list[ResolvedPackage], approved: set[str]) -> list[Path]:

        desired = {item.tool.name for item in resolved}
        packages = self.installation["packages"]
        claimed: dict[str, str] = {}
        claimed_links: dict[str, str] = {}
        current_installation = self.installation
        for installation in self.store.data["installations"].values():
            for owner, receipt in installation.get("packages", {}).items():
                if installation is current_installation and owner not in desired:
                    continue
                for file in receipt.get("files", []):
                    claimed[_canonical_path(file["path"])] = owner
                for link in receipt.get("links", []):
                    claimed_links[os.path.normcase(link["path"])] = owner
        unowned: list[Path] = []
        for item in resolved:
            for link, target in self._skill_links(item.tool).items():
                link_key = os.path.normcase(str(link.absolute()))
                owner = claimed_links.get(link_key)
                if owner is not None and owner != item.tool.name:
                    raise InstallError(
                        f"skill link collision: {item.tool.name} and {owner} both own {link}"
                    )
                claimed_links[link_key] = item.tool.name
                if link.is_symlink():
                    if link.resolve() != target.resolve():
                        raise InstallError(f"refusing to replace unrelated symlink {link}")
                elif link.exists() and not any(
                    record.get("path") == str(link.absolute()) or
                    Path(record.get("path", "")).is_relative_to(link)
                    for receipt in packages.values()
                    for record in [*receipt.get("links", []), *receipt.get("files", [])]
                ):
                    raise InstallError(f"refusing to replace unowned skill directory {link}")
            for payload in self._payloads(item.tool):
                path = str(self._destination(payload).absolute())
                path_key = _canonical_path(path)
                owner = claimed.get(path_key)
                if owner is not None and owner != item.tool.name:
                    raise InstallError(f"file collision: {item.tool.name} and {owner} both own {path}")
                claimed[path_key] = item.tool.name
                destination = Path(path)
                if not destination.exists():
                    continue
                receipt = packages.get(item.tool.name)
                owned = next(
                    (record for record in receipt.get("files", []) if _canonical_path(record["path"]) == path_key),
                    None,
                ) if receipt else None
                if owned is not None:
                    shared_update = (
                        sha256(destination) == sha256(payload.source)
                        and (peer := self._owned_file_in_another_installation(path)) is not None
                        and peer.get("digest") == sha256(destination)
                    )
                    if (
                        receipt.get("version") != item.tool.version
                        and sha256(destination) != owned.get("digest")
                        and not shared_update
                        and not payload.starter
                    ):
                        raise InstallError(
                            f"cannot safely upgrade {item.tool.name}; installed file was modified: {destination}"
                        )
                    if (
                        receipt.get("version") == item.tool.version
                        and owned.get("owned")
                        and sha256(destination) != owned.get("digest")
                        and not shared_update
                        and not payload.starter
                    ):
                        raise InstallError(f"refusing to overwrite modified file {destination}")
                elif sha256(destination) != sha256(payload.source) and not payload.starter:
                    peer_owner = self._peer_file_owner(path)
                    if peer_owner is not None:
                        peer_record, _peer_pkg, peer_version = peer_owner
                        if peer_record.get("digest") != sha256(destination):
                            raise InstallError(f"refusing to overwrite modified file {destination}")
                        try:
                            older_than_peer = compare_versions(item.tool.version, peer_version) < 0
                        except CatalogueError:
                            older_than_peer = False
                        if older_than_peer:
                            raise InstallError(
                                f"cannot downgrade shared {item.tool.name} file from {peer_version} "
                                f"to {item.tool.version}: {destination}"
                            )
                    elif path_key not in approved:
                        unowned.append(destination)
        return unowned

    def reconcile(
        self,
        requested_names: set[str],
        *,
        overwrite: Iterable[Path] = (),
        adopt: Iterable[str] = (),
        _transaction: _LocalTransaction | None = None,
        _host_undo: list[tuple[str, HostAction | PreparedAction]] | None = None,
        _persist: bool = True,
        _deferred_cleanup: list[PreparedAction] | None = None,
    ) -> list[Change]:
        resolved, changes = self.plan(requested_names)
        self.preserved_starters = []
        approved = {_canonical_path(path) for path in overwrite}
        desired = {item.tool.name: item for item in resolved}
        packages = self.installation["packages"]
        if unowned := self._audit_destinations(resolved, approved):
            raise UnownedFileError(unowned)
        if products := self._audit_host_products(resolved, set(adopt)):
            raise UnownedHostProductError(
                [f"{text} ({name})" for name, texts in products.items() for text in texts]
            )

        prepared: dict[str, list[PreparedAction]] = {}
        rollback_prepared: dict[str, list[PreparedAction | None]] = {}
        host_undo = _host_undo if _host_undo is not None else []
        owns_transaction = _transaction is None
        transaction = _transaction
        if transaction is None:
            try:
                transaction = _LocalTransaction(
                    self._local_paths(resolved), self.store, self._local_links(resolved)
                )
            except OSError as exc:
                raise InstallError(str(exc)) from exc
        try:
            missing_requirements = sorted(
                {
                    requirement
                    for item in resolved
                    for requirement in item.tool.requires
                    if shutil.which(requirement) is None
                }
            )
            if missing_requirements:
                raise InstallError("missing required executable(s): " + ", ".join(missing_requirements))
            repairs: set[str] = set()
            for item in resolved:
                current = packages.get(item.tool.name)
                if item.tool.name in self._preserved:
                    continue
                if current is not None and current.get("version") == item.tool.version:
                    missing_files = any(
                        not record.get("updateCopy")
                        and record.get("owned")
                        and not Path(record["path"]).is_file()
                        for record in current.get("files", [])
                    )
                    missing_links = any(
                        not Path(record["path"]).is_symlink()
                        or Path(record["path"]).resolve() != Path(record["target"]).resolve()
                        for record in current.get("links", [])
                    )
                    missing_actions = self._missing_host_actions(item.tool)
                    cache = self._pi_caches.get((item.tool.name, item.tool.version))
                    if cache and (not cache[1].is_file() or sha256(cache[1]) != sha256(cache[0])):
                        missing_files = True
                    if self.target.platform is Platform.PI and current.get("piPackage") != self._pi_source(item.tool):
                        missing_files = True
                    if missing_files or missing_links or missing_actions:
                        repairs.add(item.tool.name)
                        prepared[item.tool.name] = _prepare_actions(missing_actions)
                if current is None or current.get("version") != item.tool.version:
                    shared_host_owner = current is None and self._owned_in_another_installation(item.tool.name)
                    actions = list(item.tool.actions) if current is None else self._missing_host_actions(item.tool)
                    local_extension_missing = any(
                        action.type == "vscode-extension" and action.data.get("source")
                        for action in self._missing_host_actions(item.tool)
                    ) if shared_host_owner else False
                    prepared[item.tool.name] = (
                        [] if shared_host_owner and not local_extension_missing else _prepare_actions(actions)
                    )
                    if current is not None and current.get("version") != item.tool.version and prepared[item.tool.name]:
                        rollback_prepared[item.tool.name] = _prepare_rollback_actions(
                            [self._receipt_action(raw) for raw in current.get("actions", [])]
                        )
            for name in self._removal_order(packages, set(desired)):
                if not self._owned_in_another_installation(name):
                    rollback_prepared[name] = _prepare_rollback_actions(
                        [self._receipt_action(raw) for raw in packages[name].get("actions", [])]
                    )
            for name in self._removal_order(packages, set(desired)):
                self._remove(name, host_undo=host_undo, rollback_actions=rollback_prepared.get(name, []))
            for item in resolved:
                current = packages.get(item.tool.name)
                if item.tool.name in self._preserved:
                    current.pop("explicit", None)
                    current["ownership"] = item.ownership
                    continue
                mode_changed = bool(
                    current is not None
                    and self.target.platform is Platform.CLAUDE
                    and any(payload.root == "skills" for payload in self._payloads(item.tool))
                    and current.get("skillMode", "copy") != self.skill_mode
                )
                if current is None or current.get("version") != item.tool.version or mode_changed:
                    replacing = current is not None
                    pi_package = None
                    if current is not None:
                        if self.target.platform is Platform.PI:
                            recorded = {
                                entry.get("source") if isinstance(entry, dict) else entry
                                for entry in current.get("fragment", {}).get("packages", [])
                            }
                            pi_package = next((
                                deepcopy(entry) for entry in self.target.read_settings().get("packages", [])
                                if isinstance(entry, dict) and entry.get("source") in recorded
                            ), None)
                        self._remove(
                            item.tool.name,
                            remove_actions=False,
                            replacement_ignores=self._ignore_locations(item.tool),
                        )
                    self._install(
                        item,
                        prepared.get(item.tool.name, []),
                        host_undo,
                        rollback_prepared.get(item.tool.name, []) if replacing else [],
                        approved,
                        pi_package,
                        replacing=replacing,
                    )
                elif item.tool.name in repairs:
                    self._install(item, prepared.get(item.tool.name, []), host_undo, [], approved)
                else:
                    current.pop("explicit", None)
                    current["ownership"] = item.ownership
                    current["dependencies"] = [dependency.name for dependency in item.tool.dependencies]
                    current["coupledDependencies"] = [
                        dependency.name
                        for dependency in item.tool.dependencies
                        if dependency.lifecycle == "coupled"
                    ]
            if _persist:
                if self.installation["packages"]:
                    self.store.save()
                else:
                    self.store.prune()
            return changes
        except Exception as exc:
            if not owns_transaction:
                raise
            rollback_errors = self._rollback(host_undo, transaction)
            detail = str(exc)
            if rollback_errors:
                detail += "; rollback also failed: " + "; ".join(rollback_errors)
            if isinstance(exc, InstallError) and not rollback_errors:
                raise
            raise InstallError(detail) from exc
        finally:
            actions = [
                action
                for group in [*prepared.values(), *rollback_prepared.values()]
                for action in group
                if action is not None
            ]
            if _deferred_cleanup is None:
                for action in actions:
                    action.cleanup()
            else:
                _deferred_cleanup.extend(actions)

    @staticmethod
    def _receipt_action(raw: dict[str, Any]) -> HostAction:
        return HostAction(raw["type"], {key: value for key, value in raw.items() if key != "type"})

    @staticmethod
    def _rollback(
        host_undo: list[tuple[str, HostAction | PreparedAction]],
        transaction: _LocalTransaction,
    ) -> list[str]:
        errors: list[str] = []
        for operation, action in reversed(host_undo):
            try:
                if operation == "uninstall":
                    assert isinstance(action, HostAction)
                    uninstall_host_action(action)
                else:
                    assert isinstance(action, PreparedAction)
                    apply_host_action(action)
            except (OSError, HostActionError) as exc:
                errors.append(str(exc))
        try:
            transaction.rollback()
        except OSError as exc:
            errors.append(str(exc))
        return errors

    def _install(
        self,
        item: ResolvedPackage,
        prepared: list[PreparedAction],
        host_undo: list[tuple[str, HostAction | PreparedAction]],
        previous_actions: list[PreparedAction | None],
        approved: set[str],
        pi_package: dict | None = None,
        *,
        replacing: bool = False,
    ) -> None:
        tool = item.tool
        files: list[dict[str, Any]] = []
        prior_receipt = self.installation["packages"].get(tool.name)
        payloads = self._payloads(tool)
        cache = self._pi_caches.get((tool.name, tool.version))
        raw_fragment = self._fragment(tool, pi_package)
        raw_companion = self._companion_fragment(tool)
        if raw_companion and self.target.companion_settings_path is None:
            raise InstallError(
                f"{tool.name}: companion_fragment is not supported for {self.target.adapter.product_name}"
            )
        needs_python = (
            "${PYTHON}" in json.dumps(raw_fragment)
            or "${PYTHON}" in json.dumps(raw_companion)
        )
        python = _python_command() if needs_python else None
        fragment = _substitute(raw_fragment, self.target, python)
        companion_fragment = _substitute(raw_companion, self.target, python)
        before = self.target.read_settings()
        style = self.target.settings_path.read_bytes() if self.target.settings_path.is_file() else b""
        base = before
        if cache and prior_receipt:
            recorded = prior_receipt.get("fragment", {}).get("packages", [])
            owned_sources = {entry.get("source") if isinstance(entry, dict) else entry for entry in recorded}
            previous = next((entry for entry in before.get("packages", [])
                             if (entry.get("source") if isinstance(entry, dict) else entry) in owned_sources), None)
            if isinstance(previous, dict) and pi_package is None:
                fragment["packages"] = [{**previous, "source": self._pi_source(tool)}]
            base = self.target.adapter.unmerge_config(before, prior_receipt.get("fragment", {}))
        merged = self.target.adapter.merge_config(base, fragment) if fragment else base
        companion_before = self.target.read_companion_settings() if companion_fragment else {}
        companion_merged = (
            self.target.adapter.companion_merge_config(companion_before, companion_fragment)
            if companion_fragment
            else companion_before
        )
        if cache:
            archive, destination = cache
            destination.parent.mkdir(parents=True, exist_ok=True)
            _copy_atomic(archive, destination)
            try:
                pi_packages.run("install", self._pi_source(tool), self.target.scope_root, self.target.is_user)
            except pi_packages.PiPackageError as exc:
                raise InstallError(str(exc)) from exc
        for payload in payloads:
            destination = self._destination(payload)
            if cache and destination.is_relative_to(pi_packages.package_root(self.target.install_root, tool.name)):
                if not destination.is_file():
                    raise InstallError(f"Pi did not install the expected package file: {destination}")
                files.append({
                    "path": str(destination.resolve()), "digest": sha256(destination), "starter": False,
                    "owned": True,
                })
                continue
            if destination.exists() and payload.starter:
                prior = next(
                    (
                        record
                        for record in (prior_receipt or {}).get("files", [])
                        if _canonical_path(record["path"]) == _canonical_path(destination)
                    ),
                    None,
                )
                other_owner = self._peer_file_owner(str(destination))
                other_record = other_owner[0] if other_owner is not None else None
                managed_digest = (
                    (prior.get("digest") if prior and prior.get("owned") else None)
                    or (other_record.get("digest") if other_record else None)
                )
                is_owned = bool((prior and prior.get("owned")) or other_record is not None)
                unmodified_owned_starter = (
                    is_owned
                    and managed_digest is not None
                    and sha256(destination) == managed_digest
                )
                if unmodified_owned_starter and sha256(destination) != sha256(payload.source):
                    older_than_peer = False
                    if other_owner is not None:
                        try:
                            older_than_peer = compare_versions(tool.version, other_owner[2]) < 0
                        except CatalogueError:
                            older_than_peer = False
                    if not older_than_peer:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        _copy_atomic(payload.source, destination)
                        if payload.executable:
                            _make_executable(destination)
                        digest = sha256(destination)
                        self._record_shared_digest(tool.name, destination, digest)
                        files.append({
                            "path": str(destination.resolve()),
                            "digest": digest,
                            "starter": True,
                            "owned": True,
                        })
                        continue
                files.append({
                    "path": str(destination.resolve()),
                    "digest": managed_digest or sha256(destination),
                    "starter": True,
                    "owned": is_owned,
                })
                if replacing and sha256(destination) != sha256(payload.source):
                    update_copy = _starter_update_path(destination)
                    written_copy: Path | None = None
                    if not update_copy.exists() or sha256(update_copy) == sha256(payload.source):
                        if not update_copy.exists():
                            update_copy.parent.mkdir(parents=True, exist_ok=True)
                            _copy_atomic(payload.source, update_copy)
                        update_digest = sha256(update_copy)
                        self._record_shared_digest(tool.name, update_copy, update_digest)
                        files.append({
                            "path": str(update_copy.resolve()),
                            "digest": update_digest,
                            "starter": False,
                            "owned": True,
                            "updateCopy": True,
                        })
                        written_copy = update_copy
                    self.preserved_starters.append((tool.name, destination, written_copy))
                continue
            if destination.exists() and sha256(destination) == sha256(payload.source):
                prior = next(
                    (
                        record
                        for record in (prior_receipt or {}).get("files", [])
                        if _canonical_path(record["path"]) == _canonical_path(destination)
                    ),
                    None,
                )
                files.append({
                    "path": str(destination.resolve()),
                    "digest": sha256(destination),
                    "starter": payload.starter,
                    "owned": bool(
                        (prior and prior.get("owned"))
                        or self._file_owned_in_another_installation(str(destination))
                    ),
                })
                continue
            if (
                destination.exists()
                and sha256(destination) != sha256(payload.source)
                and _canonical_path(destination) not in approved
                and not (
                    (peer := self._owned_file_in_another_installation(str(destination))) is not None
                    and peer.get("digest") == sha256(destination)
                )
            ):
                raise UnownedFileError([destination])
            destination.parent.mkdir(parents=True, exist_ok=True)
            _copy_atomic(payload.source, destination)
            if payload.executable:
                _make_executable(destination)
            digest = sha256(destination)
            self._record_shared_digest(tool.name, destination, digest)
            files.append({
                "path": str(destination.resolve()),
                "digest": digest,
                "starter": payload.starter,
                "owned": True,
            })

        links: list[dict[str, Any]] = []
        for link, target in self._skill_links(tool).items():
            owned = not link.is_symlink()
            if link.is_symlink():
                if link.resolve() != target.resolve():
                    raise InstallError(f"refusing to replace unrelated symlink {link}")
                owned = any(
                    record.get("path") == str(link.absolute()) and record.get("owned", True)
                    for record in (prior_receipt or {}).get("links", [])
                )
            else:
                if link.exists():
                    try:
                        link.rmdir()
                    except OSError as exc:
                        raise InstallError(f"skill directory contains unmanaged files: {link}") from exc
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(os.path.relpath(target, link.parent), target_is_directory=True)
            links.append({
                "path": str(link.absolute()), "target": str(target.absolute()), "owned": owned,
            })

        if fragment:
            if cache:
                _write_json(self.target.settings_path, merged, style)
            else:
                _write_json(self.target.settings_path, merged)
            fragment = settings_merge.additions(
                before, merged if self.target.platform is Platform.PI else fragment,
            )
            if self.target.platform is Platform.PI and prior_receipt:
                previous_fragment = deepcopy(prior_receipt.get("fragment", {}))
                if cache and prior_receipt.get("piPackage") != self._pi_source(tool):
                    previous_fragment.pop("packages", None)
                fragment = settings_merge.merge(previous_fragment, fragment)
        if companion_fragment and self.target.companion_settings_path is not None:
            _write_json(self.target.companion_settings_path, companion_merged)
            recorded_companion = settings_merge.additions(companion_before, companion_fragment)
            if (
                "version" in companion_fragment
                and "version" not in recorded_companion
                and companion_before.get("version") == companion_fragment["version"]
                and any(
                    isinstance(other_receipt.get("companion_fragment"), dict)
                    and other_receipt["companion_fragment"].get("version") == companion_fragment["version"]
                    for other_name, other_receipt in self.installation["packages"].items()
                    if other_name != tool.name
                )
            ):
                recorded_companion = {"version": companion_fragment["version"], **recorded_companion}
            if prior_receipt and isinstance(prior_receipt.get("companion_fragment"), dict):
                recorded_companion = settings_merge.merge(
                    deepcopy(prior_receipt["companion_fragment"]), recorded_companion
                )
            companion_fragment = recorded_companion
        block = f"{tool.name}:{self.target.platform.value}"
        ignore_files = []
        for path, patterns in self._ignore_locations(tool).items():
            if path.is_symlink():
                raise InstallError(f"refusing to replace symlink {path}")
            before = path.read_text(encoding="utf-8") if path.is_file() else ""
            path.parent.mkdir(parents=True, exist_ok=True)
            updated = gitignore.apply(before, block, patterns)
            temporary = path.with_name(
                f".{path.name}.harness-{os.getpid()}-{next(tempfile._get_candidate_names())}"
            )
            try:
                temporary.write_text(updated, encoding="utf-8")
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
            ignore_files.append({"path": str(path.resolve()), "block": block, "patterns": patterns})
        restorable = [previous for previous in previous_actions if previous is not None]
        restore_previous = bool(restorable)
        for action in prepared:
            apply_host_action(action)
            if action.action.type == "vscode-extension":
                identity = action.action.data["extension_id"]
                for installation in self.store.data["installations"].values():
                    peer = installation.get("packages", {}).get(tool.name)
                    if peer is not None:
                        peer["actions"] = [
                            {"type": action.action.type, **action.action.data}
                            if record.get("type") == "vscode-extension" and record.get("extension_id") == identity
                            else record
                            for record in peer.get("actions", [])
                        ]
            if restore_previous:
                host_undo.extend(("apply", previous) for previous in reversed(restorable))
                restore_previous = False
            host_undo.append(("uninstall", action.action))
        self.installation["packages"][tool.name] = {
            "version": tool.version,
            "ownership": item.ownership,
            "dependencies": [dependency.name for dependency in tool.dependencies],
            "coupledDependencies": [
                dependency.name
                for dependency in tool.dependencies
                if dependency.lifecycle == "coupled"
            ],
            "files": files,
            "links": links,
            "skillMode": self.skill_mode if links or (
                self.target.platform is Platform.CLAUDE
                and any(payload.root == "skills" for payload in self._payloads(tool))
            ) else "copy",
            "fragment": fragment,
            **({"companion_fragment": companion_fragment} if companion_fragment else {}),
            "gitignoreFiles": ignore_files,
            "actions": [{"type": action.type, **action.data} for action in tool.actions],
            **({"piPackage": self._pi_source(tool)} if cache else {}),
        }

    def _remove(
        self,
        name: str,
        remove_actions: bool = True,
        host_undo: list[tuple[str, HostAction | PreparedAction]] | None = None,
        rollback_actions: list[PreparedAction | None] | None = None,
        replacement_ignores: dict[Path, list[str]] | None = None,
    ) -> None:
        receipt = self.installation["packages"].get(name)
        if receipt is None:
            return
        native = receipt.get("piPackage") if self.target.platform is Platform.PI else None
        if native:
            for record in receipt.get("files", []):
                path = Path(record["path"])
                if (path.is_relative_to(pi_packages.package_root(self.target.install_root, name))
                        and path.is_file() and sha256(path) != record.get("digest")):
                    raise InstallError(f"refusing to remove modified Pi package file {path}")
            owned_sources = {
                entry.get("source") if isinstance(entry, dict) else entry
                for entry in receipt.get("fragment", {}).get("packages", [])
            }
            if native in owned_sources:
                style = self.target.settings_path.read_bytes() if self.target.settings_path.is_file() else b""
                try:
                    pi_packages.run("remove", native, self.target.scope_root, self.target.is_user)
                except pi_packages.PiPackageError as exc:
                    raise InstallError(str(exc)) from exc
                _write_json(self.target.settings_path, self.target.read_settings(), style)
        if remove_actions and not self._owned_in_another_installation(name):
            old_actions = rollback_actions or []
            for index, raw in reversed(list(enumerate(receipt.get("actions", [])))):
                uninstall_host_action(self._receipt_action(raw))
                restore = old_actions[index] if index < len(old_actions) else None
                if host_undo is not None and restore is not None:
                    host_undo.append(("apply", restore))
        for record in receipt.get("files", []):
            path = Path(record["path"])
            if native and path.is_relative_to(pi_packages.package_root(self.target.install_root, name)):
                continue
            if (
                not self._file_owned_in_another_installation(record["path"])
                and record["owned"]
                and path.is_file()
                and sha256(path) == record.get("digest")
            ):
                path.unlink()
                self._prune_empty_parents(path)
        for record in receipt.get("links", []):
            link = Path(record["path"])
            if (
                record.get("owned", True)
                and link.is_symlink()
                and link.resolve() == Path(record["target"]).resolve()
            ):
                link.unlink()
                try:
                    link.parent.rmdir()
                except OSError:
                    pass
        fragment = receipt.get("fragment")
        if isinstance(fragment, dict) and fragment and self.target.settings_path.is_file():
            if self.target.settings_path.is_symlink():
                raise InstallError(f"refusing to modify symlink {self.target.settings_path}")
            shared: list[dict] = []
            for other_name, other_receipt in self.installation["packages"].items():
                if other_name == name:
                    continue
                other_fragment = other_receipt.get("fragment")
                tool = self.available.get(other_name)
                if tool is not None:
                    raw = self._fragment(tool)
                    if raw:
                        try:
                            other_fragment = _substitute(raw, self.target, _python_command())
                        except InstallError:
                            pass
                if isinstance(other_fragment, dict) and other_fragment:
                    shared.append(other_fragment)
            fragment = settings_merge.remove_shared(fragment, shared)
            if not fragment:
                fragment = None
        if isinstance(fragment, dict) and fragment and self.target.settings_path.is_file():
            updated = self.target.adapter.unmerge_config(self.target.read_settings(), fragment)
            if self.target.platform is Platform.GROK and not updated:
                self.target.settings_path.unlink()
                self._prune_empty_parents(self.target.settings_path)
            else:
                _write_json(self.target.settings_path, updated)
        companion_path = self.target.companion_settings_path
        companion_fragment = receipt.get("companion_fragment")
        if (
            companion_path is not None
            and isinstance(companion_fragment, dict)
            and companion_fragment
            and companion_path.is_file()
        ):
            if companion_path.is_symlink():
                raise InstallError(f"refusing to modify symlink {companion_path}")
            shared_companion: list[dict] = []
            for other_name, other_receipt in self.installation["packages"].items():
                if other_name == name:
                    continue
                other_companion = other_receipt.get("companion_fragment")
                tool = self.available.get(other_name)
                if tool is not None:
                    raw = self._companion_fragment(tool)
                    if raw:
                        try:
                            other_companion = _substitute(
                                raw,
                                self.target,
                                _python_command() if "${PYTHON}" in json.dumps(raw) else None,
                            )
                        except InstallError:
                            pass
                if isinstance(other_companion, dict) and other_companion:
                    shared_companion.append(other_companion)
            companion_fragment = settings_merge.remove_shared(companion_fragment, shared_companion)
            if isinstance(companion_fragment, dict) and companion_fragment:
                updated_companion = self.target.adapter.companion_unmerge_config(
                    self.target.read_companion_settings(), companion_fragment
                )
                if updated_companion:
                    _write_json(companion_path, updated_companion)
                else:
                    companion_path.unlink()
                    self._prune_empty_parents(companion_path)
        replacement_paths = {
            path.parent / pattern
            for path, patterns in (replacement_ignores or {}).items()
            for pattern in patterns
        }
        for path, block, patterns in self._receipt_ignores(receipt):
            if not path.is_file():
                continue
            if path.is_symlink():
                raise InstallError(f"refusing to modify symlink {path}")
            after = gitignore.remove(path.read_text(encoding="utf-8"), block)
            for peer_block, peer_patterns in self._gitignore_peers(name, path, set(patterns)):
                after = gitignore.apply(after, peer_block, peer_patterns)
            base = path.parent
            retained = [
                pattern for pattern in patterns
                if any(base.glob(pattern)) and base / pattern not in replacement_paths
            ]
            after = gitignore.apply(after, block, retained)
            if after.strip():
                path.write_text(after, encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        del self.installation["packages"][name]

def reconcile_targets(
    requests: list[tuple[CatalogueInstaller, set[str]]],
    *,
    overwrite: Iterable[Path] = (),
    adopt: Iterable[str] = (),
) -> list[list[Change]]:
    if not requests:
        return []
    store = requests[0][0].store
    if any(installer.store is not store for installer, _ in requests):
        raise InstallError("multi-target reconciliation requires one shared receipt store")

    local_paths: set[Path] = set()
    local_links: set[Path] = set()
    for installer, requested in requests:
        resolved, _ = installer.plan(requested)
        local_paths.update(installer._local_paths(resolved))
        local_links.update(installer._local_links(resolved))
    try:
        transaction = _LocalTransaction(local_paths, store, local_links)
    except OSError as exc:
        raise InstallError(str(exc)) from exc

    host_undo: list[tuple[str, HostAction | PreparedAction]] = []
    cleanup: list[PreparedAction] = []
    try:
        changes = [
            installer.reconcile(
                requested,
                overwrite=overwrite,
                adopt=adopt,
                _transaction=transaction,
                _host_undo=host_undo,
                _persist=False,
                _deferred_cleanup=cleanup,
            )
            for installer, requested in requests
        ]
        store.prune()
        return changes
    except Exception as exc:
        rollback_errors = CatalogueInstaller._rollback(host_undo, transaction)
        detail = str(exc)
        if rollback_errors:
            detail += "; rollback also failed: " + "; ".join(rollback_errors)
        if isinstance(exc, InstallError) and not rollback_errors:
            raise
        raise InstallError(detail) from exc
    finally:
        for action in cleanup:
            action.cleanup()


def installed_packages(target: Target, store: ReceiptStore | None = None) -> dict[str, dict[str, Any]]:
    selected = store or ReceiptStore.load()
    return target.installation(selected).get("packages", {})
