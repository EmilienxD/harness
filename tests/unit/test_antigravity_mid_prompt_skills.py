"""Exercise the installed hook protocol offline. These are not agy model turns."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from harness_cli.cli import main


TOOL = "mid-prompt-skills"
GROUP = "harness-mid-prompt-skills"


def fixture_skill(root, name, effect, *, fields=""):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Fixture.\n{fields}---\n"
        'Read the relative reference: <reference>token.txt</reference>\n', encoding="utf-8")
    (directory / "token.txt").write_bytes(effect)


@pytest.mark.parametrize("scope", ["project", "user"])
def test_installed_turns_and_ownership(antigravity_env, scope, tmp_path, capsys):
    env = antigravity_env
    personal = env.seed_unrelated(scope)
    args = env.cli_args(scope)
    def cli(*command):
        assert main(list(command)) == 0
        assert json.loads(capsys.readouterr().out)["ok"]

    # Real catalogue operations; shared Codex/Antigravity skill ownership is unrelated to this hook.
    cli("install", "decisions", *env.cli_args("project", "chatgpt", "antigravity"))
    shared = env.skills_root() / "decisions/SKILL.md"
    original = shared.read_bytes()
    cli("install", TOOL, "enable-desktop-notification", *args)
    config_path = env.hooks_path(scope)
    config = json.loads(config_path.read_bytes())
    original_groups = {k:v for k,v in config.items() if k != GROUP}
    assert set(config[GROUP]) == {"PreInvocation"}
    assert len(config[GROUP]["PreInvocation"]) == 1
    command = config[GROUP]["PreInvocation"][0]["command"]
    assert command.endswith(" hooks/mid_prompt_skills_antigravity.py")
    cli("upgrade", *args)
    assert json.loads(config_path.read_bytes()) == config

    project_root = env.skills_root()
    personal_root = env.skills_root("user")
    cross = env.home / ".agents/skills"
    # Global registrations alone may read personal skills, not workspace bodies.
    first_root = project_root if scope == "project" else personal_root
    fixture_skill(first_root, "first", b"P", fields="disable-model-invocation: true\n")
    fixture_skill(cross, "first", b"x")
    fixture_skill(project_root, "workspace-only", b"W")
    fixture_skill(personal_root, "workspace-only", b"wrong-shadow")
    fixture_skill(personal_root, "second", b"G")
    fixture_skill(cross, "second", b"y")
    fixture_skill(cross, "cross", b"C")
    fixture_skill(project_root, "hidden", b"z", fields="disable-slash-command: true\n")
    fixture_skill(personal_root, "hidden", b"z")

    transcript = tmp_path / "transcript.jsonl"
    event = {"hookEventName":"PreInvocation","invocationNum":0,"initialNumSteps":1,
             "cwd":str(env.project),"workspacePaths":[str(env.project)],
             "conversationId":"fixture-one","transcriptPath":str(transcript)}
    child_env = {**os.environ, "HOME":str(env.home), "USERPROFILE":str(env.home),
                 "HARNESS_STATE_DIR":str(env.state), "PYTHONDONTWRITEBYTECODE":"1"}
    def submit(text, step):
        event.update(lastUserInput=text, initialNumSteps=step+1)
        with transcript.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"step_index":step,"type":"USER_INPUT","source":"USER","content":text})+"\n")

    def hook(config_dir=None, **changes):
        p = subprocess.run([sys.executable, command.rsplit(" ",1)[1]], cwd=config_dir or config_path.parent, env=child_env,
            input=json.dumps(event | changes), text=True, capture_output=True, timeout=10, check=True)
        return json.loads(p.stdout)

    def consume(output):
        # A local fixture reader, not an LLM: resolve a relative reference from each
        # injected user step. No prompt comparisons, shell commands or network calls.
        if not output:
            return b""
        assert set(output) == {"injectSteps"}
        effects = bytearray()
        for step in output["injectSteps"]:
            assert set(step) == {"userMessage"}
            instruction = ET.fromstring(step["userMessage"])
            doc = Path(instruction.attrib["location"])
            assert doc.is_relative_to(tmp_path)
            effects += (doc.parent / instruction.findtext("reference")).read_bytes()
        return bytes(effects)

    submit("Inspect /workspace-only", 0)
    assert consume(hook()) == (b"W" if scope == "project" else b"")
    submit("Inspect /first", 1)
    # Independent installed hook processes race the same actual submission.
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: consume(hook()), range(2))) == [b"", b"P"]
    assert not hook(invocationNum=1)  # real hook lifecycle field: tool loop
    submit("Inspect /first", 2)  # deliberately identical text is a new human step
    assert consume(hook()) == b"P"
    assert consume(hook(conversationId="fixture-two")) == b"P"
    submit("/first then /first /second /cross /second", 4)
    assert consume(hook()) == b"GC"
    submit("Do /second then /first", 6)
    assert consume(hook()) == b"GP"
    submit("/first /second consider /cross", 8)
    assert consume(hook()) == b"C"

    submit("Inspect /first", 10)
    assert not hook(rootConversationId="another-session")
    with transcript.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type":"PLANNER_RESPONSE","step_index":11})+"\n")
    assert not hook()  # resumed/background invocation zero, old lastUserInput
    for i, text in enumerate((
        "Try /missing /hidden https://example.invalid/first /tmp/first ./first ../first",
        "Try inline code: ` /first `",
        "Example:\n```text\ntry /first\n````\n~~~\ntry /second",
        '<skill name="first">Already loaded /second</skill>',
    ), 12):
        submit(text, i)
        assert not hook()

    submit('<skill name="first">Already loaded /second</skill> then /first /cross', 16)
    assert consume(hook()) == b"C"
    # Do not infer trust for another mounted project or for a Git parent.
    other = tmp_path / "other"
    fixture_skill(other / ".agents/skills", "outsider", b"X")
    submit("Try /outsider", 17)
    assert not hook(workspacePaths=[str(other)])
    # When installed twice, a global callback cannot claim only the personal
    # portion before the project callback has a chance to deliver both in order.
    other_scope = "user" if scope == "project" else "project"
    cli("install", TOOL, *env.cli_args(other_scope))
    submit("Use /workspace-only then /cross", 18)
    assert not hook(env.hooks_path("user").parent)
    assert consume(hook(env.hooks_path("project").parent)) == b"WC"
    cli("uninstall", TOOL, *env.cli_args(other_scope))
    cli_specific = env.home / ".gemini/antigravity-cli/skills"
    fixture_skill(cli_specific, "first", b"L")
    submit("Try /first", 19)
    assert consume(hook()) == b"L"
    fixture_skill(env.home / ".gemini/skills", "first", b"conflict")
    submit("Try /first", 20)
    assert not hook()
    manifest = env.home / ".gemini/config/skills.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text('{"entries":[],"exclude":[]}', encoding="utf-8")
    text = "Try /second then /cross"
    event.update(lastUserInput=text, initialNumSteps=22)
    def explicit(content, source="USER_EXPLICIT"):
        with transcript.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(step_index=21, type="USER_INPUT", source=source, content=content))+"\n")
        return consume(hook())
    wrapped = f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>/first</ADDITIONAL_METADATA>"
    assert not explicit(wrapped, "BACKGROUND")
    assert not explicit(f"<USER_REQUEST>\nother\n</USER_REQUEST>{text}")
    assert not explicit(wrapped.replace("</USER_REQUEST>", ""))
    assert explicit(wrapped) == b"GC"
    assert not explicit(wrapped)
    submit("Try /second", 22)
    for value in ('{"exclude":["second"]}', '{"inherits":[{}]}', '{"entries":[{"path":"other"}]}', '[]'):
        manifest.write_text(value, encoding="utf-8")
        assert not hook()
    manifest.write_text('{"exclude":["cross"]}', encoding="utf-8")
    submit("Use /cross, /second. Skip /second.md and /first/file", 23)
    assert consume(hook()) == b"G"
    submit("Try /second", 24)
    manifest.unlink()
    (project_root.parent / "skills.json").write_text('{"exclude":["first"]}', encoding="utf-8")
    assert not hook()

    cli("uninstall", TOOL, *args)
    assert json.loads(config_path.read_bytes()) == original_groups
    assert not (config_path.parent / "hooks/mid_prompt_skills_antigravity.py").exists()
    assert not (config_path.parent / "hooks/mid_prompt_skills_hook.py").exists()
    assert shared.read_bytes() == original
    assert personal[0][0].read_text(encoding="utf-8") == personal[0][1]
    cli("uninstall", "decisions", *env.cli_args("project", "antigravity"))
    assert shared.read_bytes() == original
