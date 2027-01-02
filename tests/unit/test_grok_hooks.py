from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from harness_cli.installer import CatalogueInstaller, Target, installed_packages
from harness_cli.manifest import discover
from harness_cli.platforms import Platform
from harness_cli.receipts import ReceiptStore


ROOT = Path(__file__).resolve().parents[2]
COMMAND_GUARD_HOOK = ROOT / "harness/guards/command-guard/command_guard_hook.py"
NO_NEW_DOCUMENTS_HOOK = ROOT / "harness/guards/no-new-documents/no_new_documents_hook.py"
PREFER_FEWER_COMMENTS_HOOK = ROOT / "harness/guards/prefer-fewer-comments/prefer_fewer_comments_hook.py"
DESKTOP_NOTIFICATION_PACKAGE = ROOT / "harness/productivity/enable-desktop-notification"
DESKTOP_NOTIFICATION_HOOK = DESKTOP_NOTIFICATION_PACKAGE / "enable_desktop_notification_hook.py"

GROK_HOOK_PACKAGES = (
    "command-guard",
    "no-new-documents",
    "prefer-fewer-comments",
    "enable-desktop-notification",
)


def _run_hook(
    hook_path: Path,
    payload: object,
    *,
    raw: str | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, dict | None, str]:
    result = subprocess.run(
        [sys.executable, str(hook_path), "--grok"],
        input=raw if raw is not None else json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
        cwd=cwd,
        env=env,
    )
    stdout = result.stdout.strip()
    return result.returncode, json.loads(stdout) if stdout else None, result.stderr


def _isolated_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = dict(os.environ)
    for key in ("CLAUDE_PROJECT_DIR", "GROK_WORKSPACE_ROOT", "CURSOR_PROJECT_DIR"):
        env.pop(key, None)
    env["HARNESS_STATE_DIR"] = str(tmp_path / "state")
    env["TEMP"] = str(tmp_path / "tmp")
    env["TMP"] = str(tmp_path / "tmp")
    (tmp_path / "tmp").mkdir(exist_ok=True)
    env.update(extra)
    return env


def _tui_commands(config: dict) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for event, groups in config.get("hooks", {}).items():
        entries = []
        for group in groups:
            for handler in group.get("hooks", []):
                entries.append({**handler, "_matcher": group.get("matcher")})
        result[event] = entries
    return result


@pytest.mark.parametrize("scope", ("project", "user"))
def test_grok_hook_packages_install_upgrade_and_uninstall_dual_configs(
    tmp_path, monkeypatch, scope
):
    base_python = str(Path(sys._base_executable).resolve())
    monkeypatch.setenv("HARNESS_PYTHON", base_python)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    project = tmp_path / "project"
    project.mkdir()

    available = discover()
    store = ReceiptStore.load(tmp_path / "receipts.json")
    target = (
        Target.for_user(Platform.GROK)
        if scope == "user"
        else Target.for_project(project, Platform.GROK)
    )
    installer = CatalogueInstaller(available, target, store)

    installer.reconcile(set(GROK_HOOK_PACKAGES))

    base = home if scope == "user" else project
    assert (base / ".grok/hooks/command_guard_hook.py").is_file()
    assert (base / ".grok/hooks/no_new_documents_hook.py").is_file()
    assert (base / ".grok/hooks/prefer_fewer_comments_hook.py").is_file()
    assert (base / ".grok/hooks/enable_desktop_notification_hook.py").is_file()
    assert (base / ".grok/hooks/desktop_notification.py").is_file()
    assert (base / ".harness/guards/command-guard.toml").is_file()
    assert (base / ".harness/guards/no-new-documents.toml").is_file()
    assert (base / ".harness/guards/prefer-fewer-comments.toml").is_file()
    assert (base / ".agents/skills/approve-doc-draft/SKILL.md").is_file()
    assert (base / ".agents/skills/reject-doc-draft/SKILL.md").is_file()
    assert (base / ".agents/skills/enable-desktop-notification/SKILL.md").is_file()

    tui = target.read_settings()
    ade = target.read_companion_settings()
    assert ade["version"] == 1
    assert set(tui["hooks"]) == {"PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop"}
    assert set(ade["hooks"]) == {"preToolUse", "postToolUse", "beforeSubmitPrompt", "stop"}

    tui_by_event = _tui_commands(tui)
    event_pairs = (
        ("PreToolUse", "preToolUse"),
        ("PostToolUse", "postToolUse"),
        ("UserPromptSubmit", "beforeSubmitPrompt"),
        ("Stop", "stop"),
    )
    for tui_event, ade_event in event_pairs:
        tui_cmds = {entry["command"] for entry in tui_by_event[tui_event]}
        ade_cmds = {entry["command"] for entry in ade["hooks"][ade_event]}
        assert tui_cmds == ade_cmds
        for cmd in tui_cmds:
            assert "--grok" in cmd
            assert "${" not in cmd

    cg_tui = next(e for e in tui_by_event["PreToolUse"] if "command_guard_hook.py" in e["command"])
    cg_ade = next(e for e in ade["hooks"]["preToolUse"] if "command_guard_hook.py" in e["command"])
    assert cg_tui["failClosed"] is True
    assert cg_ade["failClosed"] is True
    assert cg_tui["_matcher"] == "Bash|Shell|PowerShell|run_terminal_command"
    assert cg_ade["matcher"] == "Shell|Bash|PowerShell"

    nnd_tui = next(e for e in tui_by_event["PreToolUse"] if "no_new_documents_hook.py" in e["command"])
    nnd_ade = next(e for e in ade["hooks"]["preToolUse"] if "no_new_documents_hook.py" in e["command"])
    assert nnd_tui["failClosed"] is True
    assert nnd_ade["failClosed"] is True

    policy = base / ".harness/guards/command-guard.toml"
    custom_policy = 'version = 1\n[[rules]]\nreason = "custom"\npatterns = ["custom-danger"]\n'
    policy.write_text(custom_policy, encoding="utf-8")

    installation = target.installation(store)
    installation["packages"]["command-guard"]["version"] = "2.0.0"
    store.save()
    changes = CatalogueInstaller(available, target, ReceiptStore.load(tmp_path / "receipts.json")).reconcile(
        set(GROK_HOOK_PACKAGES)
    )
    assert any(c.package == "command-guard" and c.action == "upgrade" for c in changes)
    assert policy.read_text(encoding="utf-8") == custom_policy

    reloaded = ReceiptStore.load(tmp_path / "receipts.json")
    CatalogueInstaller(available, target, reloaded).reconcile({"command-guard"})
    assert set(installed_packages(target, reloaded)) == {"command-guard"}
    assert target.read_companion_settings()["version"] == 1
    assert set(target.read_companion_settings()["hooks"]) == {"preToolUse"}
    assert set(target.read_settings()["hooks"]) == {"PreToolUse"}

    CatalogueInstaller(available, target, reloaded).reconcile(set())
    assert not target.settings_path.exists()
    assert not target.companion_settings_path.exists()
    assert not (base / ".grok").exists()
    assert not (base / ".cursor").exists()
    assert not (base / ".agents").exists()


def test_command_guard_grok_native_and_cursor_allow_deny_and_fail_closed(tmp_path):
    project = tmp_path / "project"
    policy = project / ".harness/guards/command-guard.toml"
    policy.parent.mkdir(parents=True)
    policy.write_text(
        'version = 1\n[[rules]]\nreason = "blocked by test"\npatterns = ["rm -rf /", "danger-cmd"]\n',
        encoding="utf-8",
    )
    hook = tmp_path / "isolated" / COMMAND_GUARD_HOOK.name
    hook.parent.mkdir()
    shutil.copy2(COMMAND_GUARD_HOOK, hook)
    env = _isolated_env(tmp_path)

    code, out, err = _run_hook(
        hook,
        {
            "hookEventName": "PreToolUse",
            "toolName": "run_terminal_command",
            "toolInput": {"command": "rm -rf /"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out == {
        "decision": "deny",
        "reason": "Command blocked by command-guard policy: blocked by test.",
    }

    code, out, err = _run_hook(
        hook,
        {
            "hookEventName": "PreToolUse",
            "toolName": "run_terminal_command",
            "toolInput": {"cmd": "echo safe"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")

    code, out, err = _run_hook(
        hook,
        {
            "hook_event_name": "preToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-1",
            "tool_name": "Shell",
            "tool_input": {"command": "danger-cmd"},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out == {
        "permission": "deny",
        "user_message": "Command blocked by command-guard policy: blocked by test.",
        "agent_message": "Command blocked by command-guard policy: blocked by test.",
    }

    code, out, err = _run_hook(
        hook,
        {
            "hook_event_name": "preToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-1",
            "tool_name": "Shell",
            "tool_input": {"command": "echo safe"},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {"permission": "allow"}, "")

    code, out, err = _run_hook(
        hook,
        {
            "hook_event_name": "preToolUse",
            "cursor_version": "3.37.9",
            "tool_name": "Shell",
            "tool_input": None,
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["permission"] == "deny"
    assert "user_message" in out and "agent_message" in out

    policy.write_text("broken [ toml\n", encoding="utf-8")
    code, out, err = _run_hook(
        hook,
        {
            "hook_event_name": "preToolUse",
            "conversation_id": "conv-1",
            "tool_name": "Shell",
            "tool_input": {"command": "echo safe"},
            "cwd": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["permission"] == "deny"
    assert "policy could not be loaded safely" in out["user_message"]

    code, out, err = _run_hook(hook, None, raw="{bad json", cwd=project, env=env)
    assert (code, err) == (0, "")
    assert out["decision"] == "deny"


def test_command_guard_grok_workspace_env_fallbacks(tmp_path):
    project = tmp_path / "env-project"
    policy = project / ".harness/guards/command-guard.toml"
    policy.parent.mkdir(parents=True)
    policy.write_text(
        'version = 1\n[[rules]]\nreason = "env rule"\npatterns = ["env-blocked"]\n',
        encoding="utf-8",
    )
    hook = tmp_path / "isolated" / COMMAND_GUARD_HOOK.name
    hook.parent.mkdir()
    shutil.copy2(COMMAND_GUARD_HOOK, hook)

    for env_key in ("GROK_WORKSPACE_ROOT", "CURSOR_PROJECT_DIR"):
        env = _isolated_env(tmp_path, **{env_key: str(project)})
        code, out, err = _run_hook(
            hook,
            {"hookEventName": "PreToolUse", "toolName": "run_terminal_command", "toolInput": {"command": "env-blocked"}},
            cwd=tmp_path,
            env=env,
        )
        assert (code, err) == (0, "")
        assert out["decision"] == "deny"
        assert "env rule" in out["reason"]


def test_no_new_documents_grok_native_and_cursor_pre_prompt_and_post_flush(tmp_path):
    project = tmp_path / "project"
    policy = project / ".harness/guards/no-new-documents.toml"
    policy.parent.mkdir(parents=True)
    policy.write_text('version = 1\nprotected = ["docs/**"]\n', encoding="utf-8")
    existing = project / "docs/existing.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("existing\n", encoding="utf-8")
    env = _isolated_env(tmp_path)

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PreToolUse",
            "toolName": "write",
            "toolInput": {"file_path": "docs/new.md", "content": "# New\n"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["decision"] == "deny"
    assert "/approve-doc-draft docs/new.md" in out["reason"]

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PreToolUse",
            "toolName": "search_replace",
            "toolInput": {"file_path": "docs/missing.md", "old_string": "a", "new_string": "b"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["decision"] == "deny"

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PreToolUse",
            "toolName": "search_replace",
            "toolInput": {"file_path": "docs/existing.md", "old_string": "existing", "new_string": "updated"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PreToolUse",
            "toolName": "run_terminal_command",
            "toolInput": {"cmd": "printf hi > docs/shell.md"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["decision"] == "deny"

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "preToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "tool_name": "StrReplace",
            "tool_input": {"file_path": "docs/missing.md"},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["permission"] == "deny"
    assert "/approve-doc-draft docs/missing.md" in out["agent_message"]

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "preToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "tool_name": "StrReplace",
            "tool_input": {"file_path": "docs/existing.md"},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {"permission": "allow"}, "")

    draft = project / ".harness/doc-drafts/docs/new.md"
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text("# Approved\n", encoding="utf-8")

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "UserPromptSubmit",
            "sessionId": "grok-sess-1",
            "prompt": "@approve-doc-draft docs/new.md",
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["decision"] == "block"
    assert "Approved `docs/new.md`." in out["reason"]
    assert (project / "docs/new.md").read_text(encoding="utf-8") == "# Approved\n"

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "UserPromptSubmit",
            "sessionId": "grok-sess-1",
            "prompt": "please continue",
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-sess-1",
            "toolName": "run_terminal_command",
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "docs/new.md" in out["hookSpecificOutput"]["additionalContext"]

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-sess-1",
            "toolName": "run_terminal_command",
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")

    rejected = project / ".harness/doc-drafts/docs/drop.md"
    rejected.parent.mkdir(parents=True, exist_ok=True)
    rejected.write_text("# Drop\n", encoding="utf-8")

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "beforeSubmitPrompt",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "prompt": "/reject-doc-draft docs/drop.md",
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["continue"] is False
    assert "Discarded the draft of `docs/drop.md`." in out["user_message"]
    assert not rejected.exists()

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "beforeSubmitPrompt",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "prompt": "next task",
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {"continue": True}, "")

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "postToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "tool_name": "Write",
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert "additional_context" in out
    assert "docs/drop.md" in out["additional_context"]

    code, out, err = _run_hook(
        NO_NEW_DOCUMENTS_HOOK,
        {
            "hook_event_name": "postToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-nnd",
            "tool_name": "Write",
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")


def test_prefer_fewer_comments_grok_native_and_cursor_with_str_replace_fallback(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    env = _isolated_env(tmp_path)
    noisy = "# one\n# two\n# three\n# four\nvalue = 1\n"

    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-pfc-1",
            "toolName": "write",
            "toolInput": {"file_path": "a.py", "content": noisy},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "4-line comment" in out["hookSpecificOutput"]["additionalContext"]

    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-pfc-1",
            "toolName": "write",
            "toolInput": {"file_path": "a.py", "content": noisy},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")

    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-pfc-2",
            "toolName": "search_replace",
            "toolInput": {
                "file_path": "b.py",
                "old_string": "value = 1\n",
                "new_string": noisy,
            },
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert "4-line comment" in out["hookSpecificOutput"]["additionalContext"]

    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hookEventName": "PostToolUse",
            "sessionId": "grok-pfc-3",
            "toolName": "run_terminal_command",
            "toolInput": {"command": "printf '# one\\n# two\\n# three\\nvalue = 1\\n' > c.py"},
            "workspaceRoot": str(project),
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert "3-line comment" in out["hookSpecificOutput"]["additionalContext"]

    disk_file = project / "fallback.py"
    disk_file.write_text(noisy, encoding="utf-8")
    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hook_event_name": "postToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-pfc-1",
            "tool_name": "StrReplace",
            "tool_input": {"file_path": str(disk_file)},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, err) == (0, "")
    assert "additional_context" in out
    assert "hookSpecificOutput" not in out
    assert "4-line comment" in out["additional_context"]

    code, out, err = _run_hook(
        PREFER_FEWER_COMMENTS_HOOK,
        {
            "hook_event_name": "postToolUse",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-pfc-2",
            "tool_name": "Write",
            "tool_input": {"file_path": "clean.py", "content": "value = 1\n"},
            "workspace_roots": [str(project)],
        },
        cwd=tmp_path,
        env=env,
    )
    assert (code, out, err) == (0, {}, "")


def _load_desktop_hook(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.syspath_prepend(str(DESKTOP_NOTIFICATION_PACKAGE))
    spec = importlib.util.spec_from_file_location(
        "grok_desktop_notification_hook", DESKTOP_NOTIFICATION_HOOK
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_desktop_notification_grok_native_toggle_and_shutdown_filtering(tmp_path, monkeypatch):
    hook = _load_desktop_hook(tmp_path, monkeypatch)
    notifications: list[tuple[str, str]] = []
    monkeypatch.setattr(hook, "backend_available", lambda: True)
    monkeypatch.setattr(hook, "send_notification", lambda title, body: notifications.append((title, body)))

    workspace = tmp_path / "my-grok-repo"
    workspace.mkdir()
    session_id = "grok-session-42"

    res = hook.handle(
        {
            "hookEventName": "UserPromptSubmit",
            "sessionId": session_id,
            "prompt": "/enable-desktop-notification",
            "workspaceRoot": str(workspace),
        },
        "grok",
    )
    assert res == {"decision": "block", "reason": "Desktop notifications enabled for this session."}
    expected_state = (
        tmp_path
        / "state/desktop-notification/grok"
        / f"{hashlib.sha256(session_id.encode('utf-8')).hexdigest()}.json"
    )
    assert expected_state.is_file()

    assert (
        hook.handle(
            {"hookEventName": "UserPromptSubmit", "sessionId": session_id, "prompt": "regular prompt"},
            "grok",
        )
        == {}
    )

    assert (
        hook.handle(
            {
                "hookEventName": "Stop",
                "sessionId": session_id,
                "reason": "end_turn",
                "lastAssistantMessage": "All checks passed.",
                "workspaceRoot": str(workspace),
            },
            "grok",
        )
        == {}
    )
    assert (
        hook.handle(
            {
                "hookEventName": "Stop",
                "sessionId": session_id,
                "reason": "shutdown",
                "lastAssistantMessage": "All checks passed.",
                "workspaceRoot": str(workspace),
            },
            "grok",
        )
        == {}
    )
    assert notifications == [("Grok Build: my-grok-repo", "All checks passed.")]

    res = hook.handle(
        {
            "hookEventName": "UserPromptSubmit",
            "sessionId": session_id,
            "prompt": "@enable-desktop-notification --disable",
        },
        "grok",
    )
    assert res == {"decision": "block", "reason": "Desktop notifications disabled for this session."}
    assert not expected_state.exists()


def test_desktop_notification_grok_cursor_schema_and_status_handling(
    tmp_path, monkeypatch, capsys
):
    hook = _load_desktop_hook(tmp_path, monkeypatch)
    notifications: list[tuple[str, str]] = []
    monkeypatch.setattr(hook, "backend_available", lambda: True)
    monkeypatch.setattr(hook, "send_notification", lambda title, body: notifications.append((title, body)))

    workspace = tmp_path / "ade-project"
    workspace.mkdir()

    res = hook.handle(
        {
            "hook_event_name": "beforeSubmitPrompt",
            "cursor_version": "3.37.9",
            "conversation_id": "conv-notify-1",
            "prompt": "@enable-desktop-notification",
            "workspace_roots": [str(workspace)],
        },
        "grok",
    )
    assert res == {
        "continue": False,
        "user_message": "Desktop notifications enabled for this session.",
    }

    assert (
        hook.handle(
            {
                "hook_event_name": "beforeSubmitPrompt",
                "cursor_version": "3.37.9",
                "conversation_id": "conv-notify-1",
                "prompt": "do some work",
                "workspace_roots": [str(workspace)],
            },
            "grok",
        )
        == {"continue": True}
    )

    assert (
        hook.handle(
            {
                "hook_event_name": "stop",
                "cursor_version": "3.37.9",
                "conversation_id": "conv-notify-1",
                "status": "aborted",
                "workspace_roots": [str(workspace)],
            },
            "grok",
        )
        == {}
    )
    assert notifications == []

    assert (
        hook.handle(
            {
                "hook_event_name": "stop",
                "cursor_version": "3.37.9",
                "conversation_id": "conv-notify-1",
                "status": "completed",
                "last_assistant_message": "Finished refactoring.",
                "workspace_roots": [str(workspace)],
            },
            "grok",
        )
        == {}
    )
    assert (
        hook.handle(
            {
                "hook_event_name": "stop",
                "cursor_version": "3.37.9",
                "conversation_id": "conv-notify-1",
                "status": "error",
                "workspace_roots": [str(workspace)],
            },
            "grok",
        )
        == {}
    )
    assert notifications == [
        ("Grok Build: ade-project", "Finished refactoring."),
        ("Grok Build: ade-project", "Turn failed."),
    ]

    def fail_delivery(*args):
        raise RuntimeError("toast failed")

    monkeypatch.setattr(hook, "send_notification", fail_delivery)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "hook_event_name": "stop",
                    "cursor_version": "3.37.9",
                    "conversation_id": "conv-notify-1",
                    "status": "completed",
                }
            )
        ),
    )
    assert hook.main(["--grok"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    assert "Desktop notification failed: toast failed" in captured.err
