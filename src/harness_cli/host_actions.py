"""Verified machine-level catalogue actions."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from harness_cli.local_sources import extension_fingerprint
from harness_cli.manifest import HostAction


class HostActionError(RuntimeError):
    pass


def _github_token() -> str | None:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    if shutil.which("gh") is None:
        return None
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    discovered = result.stdout.strip()
    return discovered if result.returncode == 0 and discovered else None


def _vscode_executable() -> str | None:
    return next(
        (found for name in ("code", "code-insiders", "codium") if (found := shutil.which(name))),
        None,
    )


_listings: dict[tuple[str, ...], list[str] | None] = {}


def forget_host_products() -> None:
    """Drop the cached inventories after something changes them."""
    _listings.clear()


def _listing(command: list[str]) -> list[str] | None:
    """Return a host inventory once per process; listing one is slow."""
    key = tuple(command)
    if key not in _listings:
        result = subprocess.run(command, capture_output=True, text=True)
        _listings[key] = result.stdout.splitlines() if result.returncode == 0 else None
    return _listings[key]


def _download_request(url: str) -> urllib.request.Request:
    """Build a release download request, authenticating private GitHub assets."""
    match = re.fullmatch(
        r"https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/]+)", url
    )
    if not match:
        return urllib.request.Request(url)
    token = _github_token()
    if not token:
        return urllib.request.Request(url)
    owner, repository, tag, asset_name = match.groups()
    headers = {"Authorization": f"Bearer {token}"}
    metadata_request = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repository}/releases/tags/{quote(tag)}",
        headers=headers,
    )
    with urllib.request.urlopen(metadata_request, timeout=60) as response:
        release = json.load(response)
    asset = next((item for item in release.get("assets", []) if item.get("name") == asset_name), None)
    if asset is None or not isinstance(asset.get("url"), str):
        raise HostActionError(f"{url}: release has no asset named {asset_name}")
    return urllib.request.Request(
        asset["url"],
        headers={**headers, "Accept": "application/octet-stream"},
    )


@dataclass
class PreparedAction:
    action: HostAction
    artifact: Path | None = None

    def cleanup(self) -> None:
        if self.artifact is not None:
            self.artifact.unlink(missing_ok=True)


def _required_string(action: HostAction, key: str) -> str:
    value = action.data.get(key)
    if not isinstance(value, str) or not value:
        raise HostActionError(f"{action.type} action requires '{key}'")
    return value


def _npm_command() -> list[str]:
    executable = shutil.which("npm")
    if not executable:
        raise HostActionError("managing a Node.js host tool requires npm on PATH")
    if Path(executable).suffix.lower() in {".cmd", ".bat", ".ps1"}:
        # Invoke npm's JS entry point directly, avoiding a Windows shell and its quoting rules.
        cli = Path(executable).parent / "node_modules/npm/bin/npm-cli.js"
        node = shutil.which("node")
        if not node or not cli.is_file():
            raise HostActionError("could not locate node and npm-cli.js beside the npm launcher")
        return [node, str(cli)]
    return [executable]


def _prepare_local_extension(action: HostAction) -> PreparedAction:
    source = Path(_required_string(action, "source"))
    version = _required_string(action, "version")
    artifact: Path | None = None
    try:
        package = json.loads((source / "package.json").read_text(encoding="utf-8"))
        if package.get("version") != version or f"{package.get('publisher')}.{package.get('name')}" != action.data["extension_id"]:
            raise HostActionError("local extension identity/version changed; rerun the installer")
        if action.data.get("fingerprint") != extension_fingerprint(source):
            raise HostActionError("local extension build inputs changed; rerun the installer")
        npm = _npm_command()
        for arguments in (["ci", "--no-audit", "--no-fund"], ["run", "package"]):
            result = subprocess.run(
                [*npm, *arguments], cwd=source, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=300,
            )
            if result.returncode:
                raise HostActionError((result.stderr or result.stdout).strip() or "local extension build failed")
        if action.data.get("fingerprint") != extension_fingerprint(source):
            raise HostActionError("local extension build inputs changed; rerun the installer")
        built = source / "dist" / f"{package['name']}-{version}.vsix"
        with zipfile.ZipFile(built) as archive:
            packaged = json.loads(archive.read("extension/package.json"))
        if packaged.get("version") != version or f"{packaged.get('publisher')}.{packaged.get('name')}" != action.data["extension_id"]:
            raise HostActionError("local VSIX identity/version does not match the selected checkout")
        with tempfile.NamedTemporaryFile(prefix="harness-local-", suffix=".vsix", delete=False) as handle:
            artifact = Path(handle.name)
        shutil.copyfile(built, artifact)
        return PreparedAction(action, artifact)
    except Exception as exc:
        if artifact is not None:
            artifact.unlink(missing_ok=True)
        if isinstance(exc, HostActionError):
            raise
        raise HostActionError(f"could not build local extension at {source}: {exc}") from exc


def _verify_wheel(action: HostAction) -> None:
    if action.type == "uv-tool" and "sha256" in action.data:
        source = Path(_required_string(action, "source"))
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != action.data["sha256"]:
            raise HostActionError("local runtime wheel missing or SHA-256 mismatch")


def prepare(action: HostAction) -> PreparedAction:
    if action.type == "uv-tool":
        _verify_wheel(action)
        _required_string(action, "source")
        _required_string(action, "package")
        return PreparedAction(action)
    if action.type == "npm-tool":
        _required_string(action, "package")
        _required_string(action, "version")
        _npm_command()
        return PreparedAction(action)
    if action.type != "vscode-extension":
        raise HostActionError(f"unsupported host action {action.type}")
    if action.data.get("source"):
        return _prepare_local_extension(action)
    url = _required_string(action, "url")
    expected_digest = _required_string(action, "sha256").lower()
    expected_size = action.data.get("size")
    if not isinstance(expected_size, int) or expected_size <= 0:
        raise HostActionError("vscode-extension action requires a positive 'size'")
    handle = tempfile.NamedTemporaryFile(prefix="harness-", suffix=".vsix", delete=False)
    path = Path(handle.name)
    try:
        request = _download_request(url)
        with urllib.request.urlopen(request, timeout=60) as response, handle:
            remaining = expected_size + 1
            while remaining:
                chunk = response.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                handle.write(chunk)
                remaining -= len(chunk)
        size = path.stat().st_size
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if size != expected_size:
            raise HostActionError(f"VSIX size mismatch: expected {expected_size}, received {size}")
        if digest != expected_digest:
            raise HostActionError("VSIX SHA-256 mismatch")
        return PreparedAction(action, path)
    except Exception as exc:
        handle.close()
        path.unlink(missing_ok=True)
        if isinstance(exc, HostActionError):
            raise
        raise HostActionError(f"could not acquire {url}: {exc}") from exc


def apply(prepared: PreparedAction) -> None:
    action = prepared.action
    _verify_wheel(action)
    if action.type == "uv-tool":
        uv = shutil.which("uv")
        if not uv:
            raise HostActionError("installing a Python host tool requires uv on PATH")
        command = [
            uv,
            "tool",
            "install",
            "--force",
            "--from",
            _required_string(action, "source"),
            _required_string(action, "package"),
        ]
        if Path(_required_string(action, "source")).is_dir():
            command.append("--no-cache")
    elif action.type == "npm-tool":
        package = _required_string(action, "package")
        version = _required_string(action, "version")
        command = [
            *_npm_command(), "install", "--global", "--engine-strict",
            "--no-audit", "--no-fund", f"{package}@{version}",
        ]
    else:
        executable = _vscode_executable()
        if not executable:
            raise HostActionError("no supported VS Code command found (tried code, code-insiders, codium)")
        if prepared.artifact is None:
            raise HostActionError("VSIX action was not prepared")
        command = [executable, "--install-extension", str(prepared.artifact), "--force"]
    result = subprocess.run(command, capture_output=True, text=True)
    forget_host_products()
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise HostActionError(detail or f"host action failed with exit code {result.returncode}")


def describe(action: HostAction) -> str:
    """Name the machine-level product an action manages, for error text."""
    if action.type == "uv-tool":
        return f"uv tool {_required_string(action, 'package')}"
    if action.type == "npm-tool":
        return f"npm tool {_required_string(action, 'package')}"
    if action.type == "vscode-extension":
        return f"VS Code extension {_required_string(action, 'extension_id')}"
    raise HostActionError(f"unsupported host action {action.type}")


def is_installed(action: HostAction) -> bool:
    """Return whether an unowned host product is already present."""
    if action.type == "uv-tool":
        uv = shutil.which("uv")
        if not uv:
            return False
        lines = _listing([uv, "tool", "list"])
        package = _required_string(action, "package").lower()
        return lines is not None and any(
            line and not line[0].isspace() and line.split()[0].lower() == package
            for line in lines
        )
    if action.type == "vscode-extension":
        executable = _vscode_executable()
        if not executable:
            return False
        lines = _listing([executable, "--list-extensions"])
        extension_id = _required_string(action, "extension_id").lower()
        return lines is not None and extension_id in {line.strip().lower() for line in lines}
    if action.type == "npm-tool":
        lines = _listing([*_npm_command(), "list", "--global", "--depth=0", "--json"])
        if lines is None:
            # npm list fails with ENOENT before the first global install in a new prefix.
            roots = _listing([*_npm_command(), "root", "--global"])
            if roots is not None and len(roots) == 1:
                root = Path(roots[0].strip())
                if root.is_absolute() and root.name == "node_modules" and not root.exists():
                    return False
            raise HostActionError("could not inspect global npm packages; refusing to change ownership")
        try:
            inventory = json.loads("\n".join(lines))
            dependencies = inventory.get("dependencies", {})
            if not isinstance(dependencies, dict):
                raise ValueError("dependencies must be an object")
        except (ValueError, AttributeError) as exc:
            raise HostActionError("invalid global npm inventory") from exc
        return _required_string(action, "package") in dependencies
    raise HostActionError(f"unsupported host action {action.type}")


def uv_tool_environment(action: HostAction) -> Path:
    uv = shutil.which("uv")
    if not uv:
        raise HostActionError("uv is required to locate the installed runtime")
    roots = _listing([uv, "tool", "dir"])
    if roots is None or len(roots) != 1 or not Path(roots[0]).is_absolute():
        raise HostActionError("could not inspect the uv tool directory")
    package = _required_string(action, "package")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", package):
        raise HostActionError("invalid uv tool package")
    return Path(roots[0]) / package


def is_current(action: HostAction) -> bool:
    """Check the installed revision separately from presence and ownership."""
    if action.type == "uv-tool":
        uv = shutil.which("uv")
        if not uv:
            return False
        environment = uv_tool_environment(action)
        package = _required_string(action, "package")
        paths = [environment / "Lib" / "site-packages", *environment.glob("lib/python*/site-packages")]
        normalize = lambda name: re.sub(r"[-_.]+", "-", name).lower()
        distribution = next((
            item for item in importlib.metadata.distributions(path=[str(path) for path in paths])
            if normalize(item.metadata.get("Name", "")) == normalize(package)
        ), None)
        if distribution is None:
            return False
        try:
            direct = json.loads(distribution.read_text("direct_url.json") or "null")
            if not isinstance(direct, dict):
                return False
            source = _required_string(action, "source")
            if "sha256" in action.data:
                _verify_wheel(action)
                if direct.get("url") != Path(source).resolve().as_uri():
                    return False
                # uv does not record an archive hash for local wheels. Verify the
                # actual pure-Python payload rather than treating a path as a version.
                site = Path(distribution.locate_file("")).resolve()
                with zipfile.ZipFile(source) as wheel:
                    for member in wheel.infolist():
                        if member.is_dir() or member.filename.endswith(".dist-info/RECORD"):
                            continue
                        installed = (site / member.filename).resolve()
                        if not installed.is_relative_to(site) or not installed.is_file():
                            return False
                        if installed.read_bytes() != wheel.read(member):
                            return False
                return True
            if Path(source).is_dir():
                project = tomllib.loads((Path(source) / "pyproject.toml").read_text(encoding="utf-8"))["project"]
                return direct.get("url") == Path(source).resolve().as_uri() and distribution.version == project["version"]
            location, _, fragment = source.removeprefix("git+").partition("#")
            repository, _, commit = location.rpartition("@")
            vcs = direct.get("vcs_info", {})
            return (
                direct.get("url", "").removesuffix(".git").rstrip("/") == repository.removesuffix(".git").rstrip("/")
                and vcs.get("vcs") == "git"
                and vcs.get("commit_id", "").lower() == commit.lower()
                and direct.get("subdirectory", "") == parse_qs(fragment).get("subdirectory", [""])[0]
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
    if action.type == "vscode-extension":
        executable = _vscode_executable()
        if not executable:
            return False
        version = action.data.get("version")
        if not version:
            filename = urlsplit(_required_string(action, "url")).path.rsplit("/", 1)[-1]
            match = re.search(r"-(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\.vsix$", filename)
            if match is None:
                raise HostActionError("VSIX action requires a version or a versioned artifact filename")
            version = match[1]
        lines = _listing([executable, "--list-extensions", "--show-versions"])
        expected = f"{_required_string(action, 'extension_id')}@{version}".lower()
        return lines is not None and expected in {line.strip().lower() for line in lines}
    if action.type == "npm-tool":
        if not is_installed(action):
            return False
        lines = _listing([*_npm_command(), "list", "--global", "--depth=0", "--json"])
        inventory = json.loads("\n".join(lines or []))
        entry = inventory["dependencies"][_required_string(action, "package")]
        return isinstance(entry, dict) and entry.get("version") == _required_string(action, "version")
    raise HostActionError(f"unsupported host action {action.type}")


def uninstall(action: HostAction) -> None:
    if action.type == "uv-tool":
        uv = shutil.which("uv")
        if not uv:
            raise HostActionError("removing a Python host tool requires uv on PATH")
        command = [uv, "tool", "uninstall", _required_string(action, "package")]
    elif action.type == "vscode-extension":
        executable = _vscode_executable()
        if not executable:
            raise HostActionError("no supported VS Code command found (tried code, code-insiders, codium)")
        command = [executable, "--uninstall-extension", _required_string(action, "extension_id")]
    elif action.type == "npm-tool":
        command = [
            *_npm_command(), "uninstall", "--global", "--no-audit", "--no-fund",
            _required_string(action, "package"),
        ]
    else:
        raise HostActionError(f"unsupported host action {action.type}")
    if not is_installed(action):
        return
    result = subprocess.run(command, capture_output=True, text=True)
    forget_host_products()
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise HostActionError(detail or f"host uninstall failed with exit code {result.returncode}")
