from harness_cli.settings_merge import merge, unmerge


def hook(command, *args):
    return {"type": "command", "command": command, "args": list(args)}


def group(*hooks, matcher=None):
    entry = {"hooks": list(hooks)}
    if matcher is not None:
        entry["matcher"] = matcher
    return entry


COMMIT = {"hooks": {"UserPromptSubmit": [group(hook("python", "/x/commit.py"))]}}
PUBLISH = {"hooks": {"UserPromptSubmit": [group(hook("python", "/x/publish.py"))]}}


def test_merge_into_empty():
    assert merge({}, COMMIT) == COMMIT


def test_merge_is_idempotent():
    once = merge({}, COMMIT)
    assert merge(once, COMMIT) == once


def test_merge_stacks_two_tools_in_one_group():
    both = merge(merge({}, COMMIT), PUBLISH)
    entries = both["hooks"]["UserPromptSubmit"]
    assert len(entries) == 1
    assert len(entries[0]["hooks"]) == 2


def test_merge_keeps_user_hooks_and_other_keys():
    user = {
        "model": "opus",
        "hooks": {"UserPromptSubmit": [group(hook("bash", "/mine.sh"))]},
        "permissions": {"allow": ["Bash(ls:*)"]},
    }
    merged = merge(user, COMMIT)
    assert merged["model"] == "opus"
    assert merged["permissions"]["allow"] == ["Bash(ls:*)"]
    commands = [h["args"][0] for h in merged["hooks"]["UserPromptSubmit"][0]["hooks"]]
    assert commands == ["/mine.sh", "/x/commit.py"]


def test_different_matchers_stay_separate():
    a = {"hooks": {"PreToolUse": [group(hook("x"), matcher="Bash")]}}
    b = {"hooks": {"PreToolUse": [group(hook("y"), matcher="Write")]}}
    merged = merge(a, b)
    assert len(merged["hooks"]["PreToolUse"]) == 2


def test_permission_strings_dedupe():
    base = {"permissions": {"allow": ["Bash(ls:*)"]}}
    merged = merge(base, {"permissions": {"allow": ["Bash(ls:*)", "Bash(gh:*)"]}})
    assert merged["permissions"]["allow"] == ["Bash(ls:*)", "Bash(gh:*)"]


def test_scalars_are_overwritten():
    assert merge({"model": "sonnet"}, {"model": "opus"}) == {"model": "opus"}


def test_unmerge_is_inverse_of_merge():
    base = {"model": "opus", "hooks": {"UserPromptSubmit": [group(hook("bash", "/mine.sh"))]}}
    assert unmerge(merge(base, COMMIT), COMMIT) == base


def test_unmerge_from_empty_base_leaves_nothing():
    assert unmerge(merge({}, COMMIT), COMMIT) == {}


def test_unmerge_only_removes_own_entries():
    stacked = merge(merge({}, COMMIT), PUBLISH)
    remaining = unmerge(stacked, COMMIT)
    assert remaining == PUBLISH


def test_unmerge_ignores_absent_fragment():
    base = {"model": "opus"}
    assert unmerge(base, COMMIT) == base


def test_unmerge_leaves_user_edited_values_alone():
    merged = merge({}, {"model": "opus"})
    merged["model"] = "sonnet"
    assert unmerge(merged, {"model": "opus"}) == {"model": "sonnet"}


def test_reinstall_with_reresolved_interpreter_replaces_in_place():
    old = merge({}, {"hooks": {"PreToolUse": [group(hook("python3", "/x/h.py"), matcher="Edit")]}})
    fragment = {"hooks": {"PreToolUse": [group(hook("/usr/bin/python3", "/x/h.py"), matcher="Edit")]}}
    merged = merge(old, fragment)
    assert merged["hooks"]["PreToolUse"][0]["hooks"] == [hook("/usr/bin/python3", "/x/h.py")]


def test_unmerge_matches_hook_despite_interpreter_drift():
    installed = merge({}, {"hooks": {"PreToolUse": [group(hook("/usr/bin/python3", "/x/h.py"), matcher="Edit")]}})
    fragment = {"hooks": {"PreToolUse": [group(hook("python3", "/x/h.py"), matcher="Edit")]}}
    assert unmerge(installed, fragment) == {}


def test_exec_hooks_with_different_args_still_stack():
    merged = merge(
        {"hooks": {"PreToolUse": [group(hook("python", "/x/a.py"), matcher="Edit")]}},
        {"hooks": {"PreToolUse": [group(hook("python", "/x/b.py"), matcher="Edit")]}},
    )
    assert len(merged["hooks"]["PreToolUse"][0]["hooks"]) == 2


def test_fragment_hook_merges_into_user_group_with_same_scope():
    user = {"hooks": {"UserPromptSubmit": [group(hook("bash", "/mine.sh"))]}}
    merged = merge(user, COMMIT)
    entries = merged["hooks"]["UserPromptSubmit"]
    assert len(entries) == 1
    assert [h["args"][0] for h in entries[0]["hooks"]] == ["/mine.sh", "/x/commit.py"]


def test_unmerge_finds_own_hook_in_user_group():
    base = {"model": "opus", "hooks": {"UserPromptSubmit": [group(hook("bash", "/mine.sh"))]}}
    assert unmerge(merge(base, COMMIT), COMMIT) == base


def test_catchall_matchers_normalize_into_matcherless_group():
    a = {"hooks": {"PreToolUse": [group(hook("x"), matcher=".*")]}}
    b = {"hooks": {"PreToolUse": [group(hook("y"), matcher="")]}}
    merged = merge(a, b)
    entries = merged["hooks"]["PreToolUse"]
    assert entries == [group(hook("x"), hook("y"))]


def test_star_catchall_normalizes_into_matcherless_group():
    user = {"hooks": {"PreToolUse": [group(hook("x"), matcher="*")]}}
    fragment = {"hooks": {"PreToolUse": [group(hook("y"))]}}

    assert merge(user, fragment)["hooks"]["PreToolUse"] == [
        group(hook("x"), hook("y"))
    ]


def test_unmerge_emptied_matchless_group_is_dropped():
    merged = merge({}, COMMIT)
    assert unmerge(merged, COMMIT) == {}


def test_same_script_with_different_launcher_flags_is_one_hook():
    old = {
        "hooks": {"UserPromptSubmit": [group(hook("uv", "run", "--no-project", "--managed-python", "/x/publish.py"))]}
    }
    fragment = {
        "hooks": {"UserPromptSubmit": [group(hook("uv", "run", "--no-project", "--no-managed-python", "/x/publish.py"))]}
    }
    merged = merge(old, fragment)
    entries = merged["hooks"]["UserPromptSubmit"]
    assert len(entries) == 1
    assert len(entries[0]["hooks"]) == 1
    assert ".py" in entries[0]["hooks"][0]["args"][-1]


def test_shell_form_hooks_for_different_scripts_still_stack():
    old = {"hooks": {"UserPromptSubmit": [group({
        "type": "command", "command": "uv run .codex/hooks/a.py"
    })]}}
    fragment = {"hooks": {"UserPromptSubmit": [group({
        "type": "command", "command": "uv run .codex/hooks/b.py"
    })]}}
    hooks = merge(old, fragment)["hooks"]["UserPromptSubmit"][0]["hooks"]
    assert len(hooks) == 2


def test_uninstall_removes_hook_regardless_of_launcher_flags():
    installed = {
        "hooks": {"UserPromptSubmit": [group(hook("uv", "run", "--no-project", "--managed-python", "/x/publish.py"))]}
    }
    fragment = {
        "hooks": {"UserPromptSubmit": [group(hook("uv", "run", "--no-project", "--no-managed-python", "/x/publish.py"))]}
    }
    assert unmerge(installed, fragment) == {}


def test_empty_args_commands_are_identified_by_command():
    a = {"hooks": {"PreToolUse": [group(hook("make lint"), matcher="Edit")]}}
    b = {"hooks": {"PreToolUse": [group(hook("make test"), matcher="Edit")]}}
    merged = merge(a, b)
    assert len(merged["hooks"]["PreToolUse"][0]["hooks"]) == 2


def test_flat_cursor_hooks_keep_same_script_with_different_matchers_distinct():
    first = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {"command": "python /repo/.grok/hooks/guard.py --grok", "matcher": "Shell"},
            ]
        },
    }
    second = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {"command": "python /repo/.grok/hooks/guard.py --grok", "matcher": "Write"},
            ]
        },
    }
    merged = merge(first, second)
    assert merged["version"] == 1
    assert [entry["matcher"] for entry in merged["hooks"]["preToolUse"]] == ["Shell", "Write"]

    after_remove_first = unmerge(merged, first)
    assert after_remove_first == second


def test_flat_cursor_hook_normalizes_grok_and_cursor_hook_paths_across_interpreters():
    installed = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {"command": "C:/Python312/python.exe C:/proj/.grok/hooks/guard.py --grok", "matcher": "Shell"},
                {"command": "/usr/bin/python3 /repo/.cursor/hooks/other.py --grok", "matcher": "Write"},
            ]
        },
    }
    updated = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {"command": "/opt/python3/bin/python /other/.grok/hooks/guard.py --grok", "matcher": "Shell"},
                {"command": "python3 .cursor/hooks/other.py --grok", "matcher": "Write"},
            ]
        },
    }
    merged = merge(installed, updated)
    assert merged == updated
    assert unmerge(installed, updated) == {}


def test_unmerge_preserves_cursor_version_while_user_hooks_remain_and_drops_when_empty():
    fragment = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {"command": "python /repo/.grok/hooks/guard.py --grok", "matcher": "Shell"},
            ]
        },
    }
    user_hook = {"command": "./hooks/format.sh"}
    with_user = merge({"version": 1, "hooks": {"afterFileEdit": [user_hook]}}, fragment)

    after_with_user = unmerge(with_user, fragment)
    assert after_with_user == {"version": 1, "hooks": {"afterFileEdit": [user_hook]}}

    standalone = merge({}, fragment)
    assert unmerge(standalone, fragment) == {}
