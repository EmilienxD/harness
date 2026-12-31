"""Include the old standalone toolkit; paired resources already live under src/."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class ToolkitBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root).parent
        old = root / "subagents-toolkit/SKILL.md"
        if not old.is_file():
            # Building a wheel from an sdist: all resources already live under src/.
            return
        dest = ("src/" if self.target_name == "sdist" else "") + "subagents_runtime/resources/"
        includes = build_data["force_include"]
        includes[str(old)] = dest + "subagents-toolkit.md"
