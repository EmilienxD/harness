"""Lay down *only* the preview skills into a new, empty, disposable skills root."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess

SOURCE = Path(__file__).resolve().parents[1] / "runtime/src/subagents_runtime/resources/paired"
SKILLS = ("subagents-toolkit", "connect-agent", "reply-to-agent")


def stage(skills, runtime, provider):
    runtime = runtime.resolve(strict=True)
    # Reject the same-named ephemeral installer before copying anything.
    subprocess.run([str(runtime), "channel", "invite", "--help"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([str(runtime), "worker", "start", "--help"], check=True, stdout=subprocess.DEVNULL)
    if skills.exists() and any(skills.iterdir()):
        raise ValueError("use an empty disposable skills root")
    skills.mkdir(parents=True, exist_ok=True)
    for name in SKILLS:
        dest = skills / name
        shutil.copytree(SOURCE / "operations", dest)
        shutil.copyfile(SOURCE / name / "SKILL.md", dest / "SKILL.md")
        if provider == "chatgpt":
            (dest / "agents").mkdir()
            shutil.copyfile(SOURCE / name / "chatgpt/openai.yaml", dest / "agents/openai.yaml")
        (dest / "scripts/runtime.json").write_text(json.dumps({"runtime": str(runtime)}), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skills-root", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--provider", choices=("claude", "chatgpt", "pi", "antigravity"), required=True)
    args = parser.parse_args()
    stage(args.skills_root, args.runtime, args.provider)
