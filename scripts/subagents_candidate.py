"""Generate an isolated --local catalogue from a built candidate wheel, not a release pin."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import zipfile
from email.parser import BytesParser
from pathlib import Path

VERSION = "3.4.0"
SKILLS = ("subagents-toolkit", "connect-agent", "reply-to-agent")
PROVIDERS = ("claude", "chatgpt", "pi", "antigravity")


def build(wheel: Path, destination: Path, tool_dir: Path):
    # The generated payload pairs this wheel with the exact uv persistent executable.
    # This is intentionally not an ordinary, relocatable or published catalogue.
    if not tool_dir.is_absolute():
        raise ValueError("tool_dir must be the absolute isolated UV_TOOL_DIR")
    runtime = (
        tool_dir
        / "harness-subagents-runtime"
        / ("Scripts/harness.exe" if os.name == "nt" else "bin/harness")
    )
    with zipfile.ZipFile(wheel) as archive:
        (metadata,) = [
            f for f in archive.namelist() if f.endswith(".dist-info/METADATA")
        ]
        meta = BytesParser().parsebytes(archive.read(metadata))
        if (meta["Name"], meta["Version"]) != ("harness-subagents-runtime", VERSION):
            raise ValueError("unexpected runtime wheel name/version")
        destination.mkdir(parents=True, exist_ok=False)
        (destination / ".harness-catalogue-overlay").write_text(
            "bundled-v1\n", encoding="utf-8"
        )
        pkg = destination / "harness/productivity/subagents"
        pkg.mkdir(parents=True)
        shutil.copyfile(wheel, pkg / wheel.name)
        digest = hashlib.sha256((pkg / wheel.name).read_bytes()).hexdigest()
        manifest = [
            f'name = "subagents"\npi_package = true\nversion = "{VERSION}"\ndescription = "Local paired discussions and explicit background workers"'
        ]
        manifest += [
            f'[platforms.{p}]\nstatus = "supported"'
            + (
                '\nreason = "Local packaging only: no authenticated ACP session, turn or resumption certified."'
                if p == "antigravity"
                else ""
            )
            for p in PROVIDERS
        ]
        manifest.append(
            f'[[actions]]\ntype = "uv-tool"\npackage = "harness-subagents-runtime"\nlocal_wheel = {json.dumps(wheel.name)}\nbound_tool_dir = {json.dumps(str(tool_dir))}\nsha256 = "{digest}"'
        )

        def add(source, dest, content, codex_only=False):
            path = pkg / source
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            manifest.append(
                f'[[files]]\nsrc = "{source}"\ndest = "{dest}"\nroot = "skills"'
                + ('\nplatforms = ["chatgpt"]' if codex_only else "")
            )

        resources = "subagents_runtime/resources/paired/"
        for skill in SKILLS:
            add(
                skill + "/SKILL.md",
                skill + "/SKILL.md",
                archive.read(resources + skill + "/SKILL.md"),
            )
            meta = skill + "/chatgpt/openai.yaml"
            add(
                meta,
                skill + "/agents/openai.yaml",
                archive.read(resources + meta),
                True,
            )
            files = ["CHANNEL.md", "scripts/partner.py"]
            if skill == "subagents-toolkit":
                files += ["WORKERS.md", "scripts/worker.py"]
            for name in files:
                add(
                    "operations/" + name,
                    skill + "/" + name,
                    archive.read(resources + "operations/" + name),
                )
            add(
                "operations/runtime.json",
                skill + "/scripts/runtime.json",
                json.dumps({"runtime": str(runtime)}).encode(),
            )
        (pkg / "harness.toml").write_text(
            "\n\n".join(manifest) + "\n", encoding="utf-8"
        )
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument(
        "--destination",
        type=Path,
        required=True,
        help="new disposable catalogue directory",
    )
    parser.add_argument(
        "--tool-dir",
        type=Path,
        required=True,
        help="absolute disposable UV_TOOL_DIR to bind",
    )
    args = parser.parse_args()
    build(args.wheel, args.destination, args.tool_dir)
