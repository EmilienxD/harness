"""Bundle canonical catalogue skills and the distinct standalone compatibility toolkit."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class ToolkitBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root).parent
        old = root / "runtime/legacy/subagents-toolkit/SKILL.md"
        if not (root / "harness.toml").is_file():
            # Building a wheel from an sdist: all resources already live under src/.
            return
        dest = ("src/" if self.target_name == "sdist" else "") + "subagents_runtime/resources/"
        includes = build_data["force_include"]
        includes[str(old)] = dest + "subagents-toolkit.md"
        for name in ("subagents-toolkit", "connect-agent", "reply-to-agent"):
            for relative in ("SKILL.md", "chatgpt/openai.yaml"):
                includes[str(root / name / relative)] = f"{dest}paired/{name}/{relative}"
