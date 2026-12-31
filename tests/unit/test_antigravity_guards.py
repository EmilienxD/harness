from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness_cli.cli import main
from harness_cli.installer import CatalogueInstaller, installed_packages
from harness_cli.manifest import discover
from harness_cli.platforms import Platform
from harness_cli.settings_merge import merge, unmerge


def make_antigravity_event(
    hook_event_name: str,
    cwd: Path,
    *,
    conversation_id: str = "conv-0001",
    root_conversation_id: str | None = None,
    tool_call: dict | None = None,
    result: str = "",
    error: str = "",
    step_idx: int = 1,
    extra: dict | None = None,
) -> dict:
    payload: dict = {
        "hookEventName": hook_event_name,
        "cwd": str(cwd),
        "workspacePaths": [str(cwd)],
        "conversationId": conversation_id,
        "rootConversationId": root_conversation_id or conversation_id,
        "modelName": "gemini-4-carbon-low",
        "transcriptPath": str(cwd / ".fake-transcript.jsonl"),
        "artifactDirectoryPath": str(cwd / ".fake-artifacts"),
    }
    if tool_call is not None:
        payload["toolCall"] = tool_call
        payload["stepIdx"] = step_idx
    if hook_event_name == "PostToolUse":
        payload["result"] = result
        payload["error"] = error
    if extra:
        payload.update(extra)
    return payload


def _run_hook(
    hooks_root: Path,
    script_name: str,
    payload: dict | str,
    *,
    env_extra: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, f"hooks/{script_name}"],
        cwd=hooks_root.parent,
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=20,
    )
    return proc.returncode, proc.stdout, proc.stderr


@pytest.mark.parametrize("scope", ("project", "user"))
@pytest.mark.parametrize("remove_order", [
    ("command-guard", "prefer-fewer-comments"),
    ("prefer-fewer-comments", "command-guard"),
])
def test_antigravity_guards_install_coexist_preserve_user_hooks_and_remove_cleanly(
    scope, remove_order, antigravity_env, capsys
):
    hooks_json = antigravity_env.hooks_path(scope)
    hooks_json.parent.mkdir(parents=True, exist_ok=True)
    user_hooks = {
        "z-user-first": {
            "enabled": True,
            "PostToolUse": [
                {
                    "matcher": "read_file",
                    "hooks": [{"type": "command", "command": "node ./my-hook.js", "timeout": 10}],
                }
            ],
        },
        "a-user-second": {
            "Stop": [{"type": "command", "command": "node ./stop.js"}],
        },
    }
    hooks_json.write_text(json.dumps(user_hooks, indent=2) + "\n", encoding="utf-8")

    assert main(["install", "command-guard", "prefer-fewer-comments", *antigravity_env.cli_args(scope)]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] is True

    data = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert list(data.keys())[:2] == ["z-user-first", "a-user-second"]
    assert data["z-user-first"] == user_hooks["z-user-first"]
    assert data["a-user-second"] == user_hooks["a-user-second"]
    assert "harness-command-guard" in data
    assert "harness-prefer-fewer-comments" in data

    cg_cmd = data["harness-command-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    assert "hooks/command_guard_antigravity.py" in cg_cmd
    assert ".claude" not in cg_cmd and ".codex" not in cg_cmd
    pfc_pre = data["harness-prefer-fewer-comments"]["PreToolUse"][0]["hooks"][0]["command"]
    pfc_post = data["harness-prefer-fewer-comments"]["PostToolUse"][0]["hooks"][0]["command"]
    assert "hooks/prefer_fewer_comments_antigravity.py" in pfc_pre
    assert "hooks/prefer_fewer_comments_antigravity.py" in pfc_post

    base = antigravity_env.home if scope == "user" else antigravity_env.project
    assert not (base / ".claude").exists()
    assert not (base / ".codex").exists()
    assert not (base / ".pi").exists()

    cg_policy = base / ".harness/guards/command-guard.toml"
    pfc_policy = base / ".harness/guards/prefer-fewer-comments.toml"
    assert cg_policy.is_file()
    assert pfc_policy.is_file()
    custom_cg = 'version = 1\n\n[[rules]]\nreason = "custom rule"\npatterns = ["custom-sentinel"]\n'
    custom_pfc = 'version = 1\n\n[limits]\nmax_comment_lines = 1\n'
    cg_policy.write_text(custom_cg, encoding="utf-8")
    pfc_policy.write_text(custom_pfc, encoding="utf-8")

    data["harness-command-guard"]["enabled"] = False
    hooks_json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    assert main(["install", "command-guard", "prefer-fewer-comments", *antigravity_env.cli_args(scope)]) == 0
    capsys.readouterr()
    after_repeat = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert after_repeat["harness-command-guard"]["enabled"] is False
    assert cg_policy.read_text(encoding="utf-8") == custom_cg

    del after_repeat["harness-command-guard"]["enabled"]
    hooks_json.write_text(json.dumps(after_repeat, indent=2) + "\n", encoding="utf-8")

    first, second = remove_order
    assert main(["uninstall", first, *antigravity_env.cli_args(scope)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    after_first = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert f"harness-{first}" not in after_first
    assert f"harness-{second}" in after_first

    assert main(["uninstall", second, *antigravity_env.cli_args(scope)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    after_second = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert after_second == user_hooks
    assert cg_policy.read_text(encoding="utf-8") == custom_cg
    assert pfc_policy.read_text(encoding="utf-8") == custom_pfc


def test_antigravity_hooks_json_emptied_when_no_user_entries_exist(antigravity_env, capsys):
    hooks_json = antigravity_env.hooks_path("project")
    assert main(["install", "command-guard", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    assert hooks_json.is_file()

    assert main(["uninstall", "command-guard", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    assert json.loads(hooks_json.read_text(encoding="utf-8")) == {}
    assert not (antigravity_env.project / ".agents/hooks").exists()


def test_settings_merge_normalizes_antigravity_hook_paths_across_interpreter_drift():
    old = {
        "harness-command-guard": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": '"C:\\Old Python\\python.exe" .agents/hooks/command_guard_antigravity.py',
                            "timeout": 15,
                        }
                    ],
                }
            ]
        }
    }
    new = {
        "harness-command-guard": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "C:/Python312/python.exe hooks/command_guard_antigravity.py",
                            "timeout": 15,
                        }
                    ],
                }
            ]
        }
    }
    merged = merge(old, new)
    hooks = merged["harness-command-guard"]["PreToolUse"][0]["hooks"]
    assert len(hooks) == 1
    assert hooks[0]["command"] == "C:/Python312/python.exe hooks/command_guard_antigravity.py"
    assert unmerge(merged, old) == {}


def test_command_guard_antigravity_denies_configured_and_allows_control(antigravity_env, capsys):
    assert main(["install", "command-guard", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    hooks_root = antigravity_env.project / ".agents/hooks"

    policy = antigravity_env.project / ".harness/guards/command-guard.toml"
    policy.write_text(
        'version = 1\n\n[[rules]]\nreason = "Do not create disposable sentinel"\npatterns = ["HARNESS_DENY_SENTINEL"]\n',
        encoding="utf-8",
    )

    for cmd in (
        "echo HARNESS_DENY_SENTINEL > sentinel.txt",
        "echo start\npython -c 'print(\"HARNESS_DENY_SENTINEL\")'",
        'bash -c "echo HARNESS_DENY_SENTINEL"',
        'powershell -Command "Set-Content sentinel.txt HARNESS_DENY_SENTINEL"',
    ):
        event = make_antigravity_event(
            "PreToolUse",
            antigravity_env.project,
            tool_call={"id": "call_1", "name": "run_command", "args": {"CommandLine": cmd}},
        )
        code, out, err = _run_hook(hooks_root, "command_guard_antigravity.py", event)
        assert code == 0, err
        parsed = json.loads(out)
        assert parsed["decision"] == "deny"
        assert "Do not create disposable sentinel" in parsed["reason"]

    allow_event = make_antigravity_event(
        "PreToolUse",
        antigravity_env.project,
        tool_call={"id": "call_2", "name": "run_command", "args": {"CommandLine": "echo hello"}},
    )
    code, out, err = _run_hook(hooks_root, "command_guard_antigravity.py", allow_event)
    assert code == 0, err
    assert json.loads(out) == {}


@pytest.mark.parametrize("bad_input", [
    "{not valid json",
    json.dumps(["not", "a", "dict"]),
    json.dumps({"hookEventName": "PreToolUse"}),
    json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {}}}),
    json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "   "}}}),
])
def test_command_guard_antigravity_fails_closed_with_exit_0_on_internal_or_payload_errors(
    bad_input, antigravity_env, capsys
):
    assert main(["install", "command-guard", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    hooks_root = antigravity_env.project / ".agents/hooks"

    code, out, err = _run_hook(hooks_root, "command_guard_antigravity.py", bad_input)
    assert code == 0, err
    parsed = json.loads(out)
    assert parsed["decision"] == "deny"
    assert parsed["reason"]


def test_command_guard_antigravity_fails_closed_on_malformed_or_missing_policy(antigravity_env, capsys):
    assert main(["install", "command-guard", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    hooks_root = antigravity_env.project / ".agents/hooks"
    policy = antigravity_env.project / ".harness/guards/command-guard.toml"
    event = make_antigravity_event(
        "PreToolUse",
        antigravity_env.project,
        tool_call={"id": "call_1", "name": "run_command", "args": {"CommandLine": "echo safe"}},
    )

    policy.write_text("version = 999\nnot valid = [", encoding="utf-8")
    code, out, _ = _run_hook(hooks_root, "command_guard_antigravity.py", event)
    assert code == 0
    assert json.loads(out)["decision"] == "deny"

    policy.unlink()
    code, out, _ = _run_hook(hooks_root, "command_guard_antigravity.py", event)
    assert code == 0
    assert json.loads(out)["decision"] == "deny"


def test_prefer_fewer_comments_antigravity_under_over_preexisting_failed_parallel_and_cooldown(
    antigravity_env, capsys, tmp_path
):
    assert main(["install", "prefer-fewer-comments", *antigravity_env.cli_args("project")]) == 0
    capsys.readouterr()
    hooks_root = antigravity_env.project / ".agents/hooks"
    env_extra = {"HARNESS_PFC_STATE_DIR": str(tmp_path / "pfc-state")}
    conv = "conv-pfc-1"

    clean_file = antigravity_env.project / "clean.py"
    pre_clean = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c1", "name": "write_file", "args": {"Path": str(clean_file), "Content": "def add(a, b):\n    return a + b\n"}},
    )
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_clean, env_extra=env_extra)[1]) == {}
    clean_file.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    post_clean = make_antigravity_event(
        "PostToolUse", antigravity_env.project, conversation_id=conv,
        tool_call=pre_clean["toolCall"], result="Created file.",
    )
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_clean, env_extra=env_extra)[1]) == {}

    noisy_file = antigravity_env.project / "noisy.py"
    noisy_content = (
        "# Line one explaining the obvious\n"
        "# Line two explaining the obvious\n"
        "# Line three explaining the obvious\n"
        "# Line four explaining the obvious\n"
        "def compute(x):\n"
        "    return x * 2\n"
    )
    pre_noisy = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c2", "name": "write_file", "args": {"Path": str(noisy_file), "Content": noisy_content}},
    )
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_noisy, env_extra=env_extra)[1]) == {}
    noisy_file.write_text(noisy_content, encoding="utf-8")
    post_noisy = make_antigravity_event(
        "PostToolUse", antigravity_env.project, conversation_id=conv,
        tool_call=pre_noisy["toolCall"], result="Created file.",
    )
    code, out, err = _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_noisy, env_extra=env_extra)
    assert code == 0, err
    resp = json.loads(out)
    assert "overwriteResult" in resp
    assert resp["overwriteResult"].startswith("Created file.\n\n[prefer-fewer-comments]\n")
    assert "noisy.py" in resp["overwriteResult"]
    assert noisy_file.read_text(encoding="utf-8") == noisy_content

    legacy_file = antigravity_env.project / "legacy.py"
    legacy_before = (
        "# Old comment 1\n# Old comment 2\n# Old comment 3\n# Old comment 4\n"
        "def old():\n    return 1\n"
    )
    legacy_file.write_text(legacy_before, encoding="utf-8")
    pre_legacy = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c3", "name": "edit_file", "args": {"Path": str(legacy_file), "Target": "return 1", "Replacement": "return 2"}},
    )
    _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_legacy, env_extra=env_extra)
    legacy_file.write_text(legacy_before.replace("return 1", "return 2"), encoding="utf-8")
    post_legacy = make_antigravity_event(
        "PostToolUse", antigravity_env.project, conversation_id=conv,
        tool_call=pre_legacy["toolCall"], result="Made 1 replacement.",
    )
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_legacy, env_extra=env_extra)[1]) == {}

    failed_file = antigravity_env.project / "failed.py"
    failed_file.write_text("x = 1\n", encoding="utf-8")
    pre_fail = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c4", "name": "edit_file", "args": {"Path": str(failed_file), "Target": "missing", "Replacement": noisy_content}},
    )
    _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_fail, env_extra=env_extra)
    post_fail = make_antigravity_event(
        "PostToolUse", antigravity_env.project, conversation_id=conv,
        tool_call=pre_fail["toolCall"], result="", error="Target not found",
    )
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_fail, env_extra=env_extra)[1]) == {}
    snaps = list((tmp_path / "pfc-state" / "snapshots").glob("*.json"))
    assert snaps == []

    par_a = antigravity_env.project / "par_a.py"
    par_b = antigravity_env.project / "par_b.py"
    pre_a = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c5a", "name": "write_file", "args": {"Path": str(par_a), "Content": noisy_content}},
    )
    pre_b = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c5b", "name": "write_file", "args": {"Path": str(par_b), "Content": noisy_content}},
    )
    _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_a, env_extra=env_extra)
    _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_b, env_extra=env_extra)
    par_a.write_text(noisy_content, encoding="utf-8")
    par_b.write_text(noisy_content, encoding="utf-8")
    post_a = make_antigravity_event("PostToolUse", antigravity_env.project, conversation_id=conv, tool_call=pre_a["toolCall"], result="Created file.")
    post_b = make_antigravity_event("PostToolUse", antigravity_env.project, conversation_id=conv, tool_call=pre_b["toolCall"], result="Created file.")
    res_a = json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_a, env_extra=env_extra)[1])
    res_b = json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_b, env_extra=env_extra)[1])
    assert "par_a.py" in res_a["overwriteResult"]
    assert "par_b.py" in res_b["overwriteResult"]

    pre_a2 = make_antigravity_event(
        "PreToolUse", antigravity_env.project, conversation_id=conv,
        tool_call={"id": "c6", "name": "write_file", "args": {"Path": str(par_a), "Content": noisy_content + "# extra\n"}},
    )
    _run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", pre_a2, env_extra=env_extra)
    par_a.write_text(noisy_content + "# extra\n# extra 2\n# extra 3\n", encoding="utf-8")
    post_a2 = make_antigravity_event("PostToolUse", antigravity_env.project, conversation_id=conv, tool_call=pre_a2["toolCall"], result="Updated file.")
    assert json.loads(_run_hook(hooks_root, "prefer_fewer_comments_antigravity.py", post_a2, env_extra=env_extra)[1]) == {}


@pytest.mark.parametrize("scope", ("project", "user"))
def test_antigravity_document_guard_lifecycle(antigravity_env, capsys, scope):
    root = antigravity_env.project
    docs = root / "docs"
    docs.mkdir()
    existing = docs / "existing.md"
    existing.write_bytes(b"old")
    args = antigravity_env.cli_args(scope)
    user_hooks = antigravity_env.seed_unrelated(scope)
    assert main(["install", "no-new-documents", "mid-prompt-skills", "command-guard", *args]) == 0
    capsys.readouterr()
    hooks_path = antigravity_env.hooks_path(scope)
    settings = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert {"personal-hook", "harness-no-new-documents", "harness-command-guard", "harness-mid-prompt-skills"} <= set(settings)
    assert len(settings["harness-no-new-documents"]["PreInvocation"]) == 1
    for skill in ("approve-doc-draft", "reject-doc-draft"):
        assert (antigravity_env.skills_root(scope) / skill / "SKILL.md").is_file()
    policy_root = root if scope == "project" else antigravity_env.home
    assert (policy_root / ".harness/guards/no-new-documents.toml").is_file()
    env = {"HOME": str(antigravity_env.home), "USERPROFILE": str(antigravity_env.home)}

    def run(event):
        code, out, err = _run_hook(hooks_path.parent / "hooks", "no_new_documents_antigravity.py", event, env_extra=env)
        assert code == 0, err
        return json.loads(out)

    def tool(name, args):
        return run(make_antigravity_event("PreToolUse", root,
            tool_call={"name": name, "id": "call", "args": args}))

    assert tool("edit_file", {"Path": str(existing), "Target": "old", "Replacement": "new"}) == {}
    existing.write_bytes(b"new")
    assert tool("write_file", {"Path": "docs/existing.md", "Content": "updated"}) == {}
    assert tool("write_file", {"Path": "other.md", "Content": "allowed"}) == {}
    assert tool("run_command", {"CommandLine": 'echo draft > "other file.md"', "Cwd": str(docs)})["decision"] == "deny"
    draft_dir = root / ".harness/doc-drafts/docs"
    for name in ("keep me.md", "discard.md"):
        response = tool("write_file", {"Path": f"docs/{name}", "Content": "draft bytes"})
        assert response["decision"] == "deny"
        assert f".harness/doc-drafts/docs/{name}" in response["reason"]
        assert not (docs / name).exists()
        relative = f".harness/doc-drafts/docs/{name}"
        assert tool("write_file", {"Path": relative, "Content": "draft bytes"}) == {}
        draft_dir.mkdir(parents=True, exist_ok=True)
        (draft_dir / name).write_bytes(b"draft bytes")
    assert tool("write_file", {"Path": ""})["decision"] == "deny"
    assert existing.read_bytes() == b"new"

    def prompt(text, step, *, source="USER", transcript_type="USER_INPUT", child=False, invocation=0, content=None, malformed=False):
        event = make_antigravity_event("PreInvocation", root,
            conversation_id="conv", root_conversation_id="parent" if child else "conv",
            extra={"invocationNum": invocation, "lastUserInput": text})
        record = json.dumps({"type": transcript_type, "source": source,
            "content": text if content is None else content, "step_index": step}) + "\n"
        Path(event["transcriptPath"]).write_text("{" if malformed else record, encoding="utf-8")
        return run(event)

    def stopped(response):
        assert response["terminationBehavior"] == "terminate"
        return response["injectSteps"][0]["errorMessage"]["userMessage"]

    assert "discard.md" in stopped(prompt("/approve-doc-draft", 1))
    assert (draft_dir / "discard.md").is_file()
    assert "keep me.md" in stopped(prompt('/approve-doc-draft "docs/keep me.md"', 2))
    assert (docs / "keep me.md").read_bytes() == b"draft bytes"
    assert not (draft_dir / "keep me.md").exists()
    (draft_dir / "keep me.md").write_bytes(b"different")
    stopped(prompt('/approve-doc-draft "docs/keep me.md"', 2))
    assert (draft_dir / "keep me.md").read_bytes() == b"different"
    stopped(prompt('/approve-doc-draft "docs/keep me.md"', 3))
    assert (docs / "keep me.md").read_bytes() == b"draft bytes"
    assert (draft_dir / "keep me.md").read_bytes() == b"different"
    assert prompt("Explain /reject-doc-draft docs/discard.md", 4).get("terminationBehavior") is None
    assert prompt("/reject-doc-draft docs/discard.md", 5, child=True) == {}
    assert prompt("/reject-doc-draft docs/discard.md", 5, invocation=1) == {}
    stopped(prompt("/reject-doc-draft docs/discard.md", 5, source="MODEL"))
    assert (draft_dir / "discard.md").exists()
    assert prompt("Continue", 5, malformed=True) == {}
    stopped(prompt("/reject-doc-draft docs/discard.md", 5, malformed=True))
    assert (draft_dir / "discard.md").exists()
    stopped(prompt("/reject-doc-draft docs/discard.md", 6, source="USER_EXPLICIT",
        content="<USER_REQUEST>/reject-doc-draft docs/discard.md</USER_REQUEST><skill>expanded</skill>"))
    assert not (draft_dir / "discard.md").exists()
    assert not (docs / "discard.md").exists()
    context = prompt("Continue", 7)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "discard.md" in context and "keep me.md" in context
    assert main(["uninstall", "no-new-documents", *args]) == 0
    capsys.readouterr()
    settings = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert "harness-no-new-documents" not in settings
    assert {"harness-mid-prompt-skills", "harness-command-guard", "personal-hook"} <= set(settings)
    assert user_hooks[0][0].read_text(encoding="utf-8") == user_hooks[0][1]
    assert not (hooks_path.parent / "hooks/no_new_documents_antigravity.py").exists()
