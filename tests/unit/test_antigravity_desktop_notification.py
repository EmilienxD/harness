"""Antigravity session-scoped desktop notification hook & installer tests."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from harness_cli.cli import main


PACKAGE = Path(__file__).resolve().parents[2] / "harness/productivity/enable-desktop-notification"


@pytest.fixture
def ag_hook(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.syspath_prepend(str(PACKAGE))
    spec = importlib.util.spec_from_file_location(
        "enable_desktop_notification_antigravity",
        PACKAGE / "enable_desktop_notification_antigravity.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pre_invocation(
    prompt: str,
    *,
    conversation_id: str = "conv-main",
    root_conversation_id: str | None = None,
    invocation_num: int = 0,
    cwd: str = "/workspace/demo-repo",
) -> dict:
    return {
        "hookEventName": "PreInvocation",
        "invocationNum": invocation_num,
        "initialNumSteps": 1,
        "lastUserInput": prompt,
        "conversationId": conversation_id,
        "rootConversationId": root_conversation_id or conversation_id,
        "cwd": cwd,
        "workspacePaths": [cwd],
    }


def _stop(
    *,
    conversation_id: str = "conv-main",
    root_conversation_id: str | None = None,
    fully_idle: bool = True,
    continuation_active: bool = False,
    execution_num: int = 0,
    termination_reason: str = "NO_TOOL_CALL",
    error: str = "",
    transcript_path: Path | None = None,
    cwd: str = "/workspace/demo-repo",
) -> dict:
    return {
        "hookEventName": "Stop",
        "conversationId": conversation_id,
        "rootConversationId": root_conversation_id or conversation_id,
        "fullyIdle": fully_idle,
        "continuationActive": continuation_active,
        "executionNum": execution_num,
        "terminationReason": termination_reason,
        "error": error,
        "transcriptPath": str(transcript_path) if transcript_path else "",
        "cwd": cwd,
        "workspacePaths": [cwd],
    }


def _write_transcript(path: Path, records: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_disabled_by_default_and_isolated_across_unrelated_child_and_forked_conversations(
    ag_hook, monkeypatch, tmp_path
):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(ag_hook, "backend_available", lambda: True)
    monkeypatch.setattr(ag_hook, "send_notification", lambda t, b: sent.append((t, b)))

    tr = _write_transcript(tmp_path / "tr.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r1", "content": "All done."},
    ])

    # Disabled by default -> no notification
    assert ag_hook.handle(_stop(conversation_id="conv-main", transcript_path=tr)) == {}
    assert sent == []

    # Enable for conv-main -> terminates with zero model turns and injects model-visible systemMessage
    enable_out = ag_hook.handle(_pre_invocation("/enable-desktop-notification", conversation_id="conv-main"))
    assert enable_out["terminationBehavior"] == "terminate"
    assert len(enable_out["injectSteps"]) == 2
    assert "enabled" in enable_out["injectSteps"][0]["errorMessage"]["userMessage"].lower()
    sys_msg = enable_out["injectSteps"][1]["systemMessage"]["systemMessage"]
    assert "already intercepted and handled" in sys_msg
    assert "SKILL.md" in sys_msg

    # Stop right after custom-hook termination -> no notification
    assert ag_hook.handle(_stop(conversation_id="conv-main", termination_reason="TERMINAL_CUSTOM_HOOK")) == {}
    assert sent == []

    # Unrelated conversation -> no notification
    assert ag_hook.handle(_stop(conversation_id="conv-other", transcript_path=tr)) == {}
    assert sent == []

    # Forked conversation (new conversationId) -> no notification
    assert ag_hook.handle(_stop(conversation_id="conv-fork-of-main", transcript_path=tr)) == {}
    assert sent == []

    # Child subagent of conv-main -> no notification
    assert ag_hook.handle(_stop(
        conversation_id="conv-child-1",
        root_conversation_id="conv-main",
        transcript_path=tr,
    )) == {}
    assert sent == []

    # Child cannot toggle notifications either
    assert ag_hook.handle(_pre_invocation(
        "/enable-desktop-notification --disable",
        conversation_id="conv-child-1",
        root_conversation_id="conv-main",
    )) == {}

    # Final top-level settlement on conv-main -> delivers exactly once with preview
    assert ag_hook.handle(_stop(conversation_id="conv-main", transcript_path=tr)) == {}
    assert sent == [("Antigravity: demo-repo", "All done.")]

    # Duplicate Stop for exact same settled response_id -> suppressed
    assert ag_hook.handle(_stop(conversation_id="conv-main", transcript_path=tr)) == {}
    assert len(sent) == 1

    # Resume same conversationId on a new turn -> still enabled and notifies once
    tr2 = _write_transcript(tmp_path / "tr2.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r1", "content": "All done."},
        {"step_index": 2, "type": "USER_INPUT", "content": "next"},
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r2", "content": "Second reply."},
    ])
    assert ag_hook.handle(_stop(conversation_id="conv-main", transcript_path=tr2)) == {}
    assert sent[-1] == ("Antigravity: demo-repo", "Second reply.")
    assert len(sent) == 2

    # Disable for conv-main -> stops future notifications and suppresses later SKILL.md read
    dis_out = ag_hook.handle(_pre_invocation("/enable-desktop-notification --disable", conversation_id="conv-main"))
    assert dis_out["terminationBehavior"] == "terminate"
    assert len(dis_out["injectSteps"]) == 2
    assert "disabled" in dis_out["injectSteps"][0]["errorMessage"]["userMessage"].lower()
    assert "already intercepted and handled" in dis_out["injectSteps"][1]["systemMessage"]["systemMessage"]
    tr3 = _write_transcript(tmp_path / "tr3.jsonl", [
        {"step_index": 4, "type": "USER_INPUT", "content": "third"},
        {"step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r3", "content": "Third reply."},
    ])
    assert ag_hook.handle(_stop(conversation_id="conv-main", transcript_path=tr3)) == {}
    assert len(sent) == 2


def test_pending_background_task_and_continuation_wait_for_final_fully_idle_settlement(
    ag_hook, monkeypatch, tmp_path
):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(ag_hook, "backend_available", lambda: True)
    monkeypatch.setattr(ag_hook, "send_notification", lambda t, b: sent.append((t, b)))

    ag_hook.handle(_pre_invocation("/enable-desktop-notification", conversation_id="conv-bg"))
    tr = _write_transcript(tmp_path / "bg.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "run grill"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r-bg", "content": "Waiting for task."},
    ])

    # Waiting Grill-like command / non-daemon background task -> fullyIdle=False -> NO notification
    assert ag_hook.handle(_stop(conversation_id="conv-bg", fully_idle=False, transcript_path=tr)) == {}
    assert sent == []

    # Continuation completes and becomes fullyIdle=True -> notifies once
    tr_final = _write_transcript(tmp_path / "bg_final.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "run grill"},
        {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "response_id": "r-final", "content": "Background job completed cleanly."},
    ])
    assert ag_hook.handle(_stop(
        conversation_id="conv-bg",
        fully_idle=True,
        continuation_active=True,
        execution_num=1,
        transcript_path=tr_final,
    )) == {}
    assert sent == [("Antigravity: demo-repo", "Background job completed cleanly.")]


def test_errors_cancellations_limits_and_missing_transcript_are_distinguishable(
    ag_hook, monkeypatch, tmp_path
):
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(ag_hook, "backend_available", lambda: True)
    monkeypatch.setattr(ag_hook, "send_notification", lambda t, b: sent.append((t, b)))

    ag_hook.handle(_pre_invocation("/enable-desktop-notification", conversation_id="conv-err"))

    # Error termination
    ag_hook.handle(_stop(conversation_id="conv-err", termination_reason="ERROR", error="rate limit exceeded"))
    assert sent[-1] == ("Antigravity: demo-repo", "Turn failed: rate limit exceeded")

    # User cancellation
    ag_hook.handle(_stop(conversation_id="conv-err", termination_reason="USER_CANCELED"))
    assert sent[-1] == ("Antigravity: demo-repo", "Turn canceled.")

    # Max invocations limit
    ag_hook.handle(_stop(conversation_id="conv-err", termination_reason="MAX_INVOCATIONS"))
    assert sent[-1] == ("Antigravity: demo-repo", "Turn stopped (MAX_INVOCATIONS).")

    # Honest fallback when transcript missing and cwd missing
    ag_hook.handle(_stop(conversation_id="conv-err", cwd="", transcript_path=tmp_path / "missing.jsonl"))
    assert sent[-1] == ("Antigravity: conv-err", "Turn completed.")


def test_nonblocking_notifier_failure_and_usage_errors(ag_hook, monkeypatch, capsys):
    monkeypatch.setattr(ag_hook, "backend_available", lambda: True)

    # Invalid argument rejected with zero model turns
    bad = ag_hook.handle(_pre_invocation("/enable-desktop-notification --bogus"))
    assert bad["terminationBehavior"] == "terminate"
    assert len(bad["injectSteps"]) == 2
    assert "Usage:" in bad["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "already intercepted and handled" in bad["injectSteps"][1]["systemMessage"]["systemMessage"]

    # Normal prompt passes through untouched (and invocationNum > 0 passes through)
    assert ag_hook.handle(_pre_invocation("Explain /enable-desktop-notification")) == {}
    assert ag_hook.handle(_pre_invocation("/enable-desktop-notification", invocation_num=1)) == {}

    # Missing backend refused cleanly
    monkeypatch.setattr(ag_hook, "backend_available", lambda: False)
    no_be = ag_hook.handle(_pre_invocation("/enable-desktop-notification"))
    assert no_be["terminationBehavior"] == "terminate"
    assert "no desktop notification backend" in no_be["injectSteps"][0]["errorMessage"]["userMessage"]

    # Notifier delivery error on Stop never blocks or returns continue
    monkeypatch.setattr(ag_hook, "backend_available", lambda: True)
    ag_hook.handle(_pre_invocation("/enable-desktop-notification", conversation_id="conv-fail"))

    def boom(title, body):
        raise RuntimeError("toast service unavailable")

    monkeypatch.setattr(ag_hook, "send_notification", boom)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_stop(conversation_id="conv-fail"))))
    assert ag_hook.main() == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    assert "toast service unavailable" in captured.err


@pytest.mark.parametrize("scope", ("project", "user"))
def test_scoped_install_upgrade_and_removal_beside_both_guards(scope, antigravity_env, capsys):
    # Install all three Antigravity hook packages together
    assert main([
        "install",
        "command-guard",
        "prefer-fewer-comments",
        "enable-desktop-notification",
        *antigravity_env.cli_args(scope),
    ]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    hooks_json = antigravity_env.hooks_path(scope)
    data = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert set(data.keys()) == {
        "harness-command-guard",
        "harness-prefer-fewer-comments",
        "harness-enable-desktop-notification",
    }
    notif_group = data["harness-enable-desktop-notification"]
    assert "PreInvocation" in notif_group and "Stop" in notif_group
    assert "hooks/enable_desktop_notification_antigravity.py" in notif_group["PreInvocation"][0]["command"]
    assert (antigravity_env.skills_root(scope) / "enable-desktop-notification/SKILL.md").is_file()
    assert not (antigravity_env.skills_root(scope) / "enable-desktop-notification/agents/openai.yaml").exists()

    # Subprocess smoke of installed hook from hooks.json directory
    hooks_parent = hooks_json.parent
    proc = subprocess.run(
        [sys.executable, "hooks/enable_desktop_notification_antigravity.py"],
        cwd=hooks_parent,
        input=json.dumps(_pre_invocation("/enable-desktop-notification --bad")),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout)["terminationBehavior"] == "terminate"

    # Remove enable-desktop-notification while keeping both guards intact
    assert main(["uninstall", "enable-desktop-notification", *antigravity_env.cli_args(scope)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    after = json.loads(hooks_json.read_text(encoding="utf-8"))
    assert set(after.keys()) == {"harness-command-guard", "harness-prefer-fewer-comments"}
    assert not (antigravity_env.skills_root(scope) / "enable-desktop-notification").exists()

    # Remove remaining guards cleanly
    assert main(["uninstall", "command-guard", "prefer-fewer-comments", *antigravity_env.cli_args(scope)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert json.loads(hooks_json.read_text(encoding="utf-8")) == {}
