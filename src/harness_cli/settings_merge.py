
from __future__ import annotations

import json
import os
import shlex
from typing import Any

Json = Any


def identity(item: Json) -> tuple:
    if isinstance(item, dict):
        if "hooks" in item:
            return ("matcher", item.get("matcher", ""))
        if "command" in item:
            matcher = item.get("matcher")
            matcher_key = () if matcher in (None, "", "*", ".*") else (matcher,)
            args = item.get("args")
            if isinstance(args, list) and args:
                return ("command", item.get("type", "command"), _operand_tail(args), *matcher_key)
            operands = _command_operand_tail(item["command"])
            if operands is not None:
                return ("command", item.get("type", "command"), operands, *matcher_key)
            return ("command", item.get("type", "command"), item["command"], *matcher_key)
        return ("obj", json.dumps(item, sort_keys=True))
    if isinstance(item, (list, dict)):
        return ("obj", json.dumps(item, sort_keys=True))
    return ("scalar", type(item).__name__, item)


def _operand_tail(args: list) -> tuple:
    for i, arg in enumerate(args):
        a = str(arg)
        if a.endswith((".py", ".sh", ".js", ".ts", ".ps1", ".bash")) or "/" in a or "\\" in a:
            return tuple(args[i:])
    for i, arg in enumerate(args):
        if arg != "run" and not str(arg).startswith("-"):
            return tuple(args[i:])
    return tuple(args)


def _command_operand_tail(command) -> tuple | None:
    if not isinstance(command, str):
        return None
    try:
        tokens = shlex.split(command, posix=not (os.name == "nt" and "\\" in command))
        tokens = [token[1:-1] if token.startswith('"') and token.endswith('"') else token
                  for token in tokens]
    except ValueError:
        return None
    for i, token in enumerate(tokens):
        normalized = token.replace("\\", "/")
        if not normalized.lower().endswith((".py", ".sh", ".js", ".ts", ".ps1", ".bash")):
            continue
        for root in (".codex/hooks/", ".claude/hooks/", ".grok/hooks/", ".cursor/hooks/"):
            marker = f"/{root}"
            if marker in normalized:
                normalized = root + normalized.rsplit(marker, 1)[1]
                break
        else:
            for ag_root in (".agents/hooks/", ".gemini/config/hooks/"):
                if normalized.startswith(ag_root):
                    normalized = "hooks/" + normalized[len(ag_root):]
                    break
                marker = f"/{ag_root}"
                if marker in normalized:
                    normalized = "hooks/" + normalized.rsplit(marker, 1)[1]
                    break
            else:
                if normalized.startswith("./hooks/"):
                    normalized = normalized[2:]
        return (normalized, *tokens[i + 1 :])
    return None


def normalize_scope(matcher) -> tuple | None:
    if not (isinstance(matcher, dict) and "hooks" in matcher):
        return None
    m = matcher.get("matcher", "")
    return ("matcher", "_any_" if m in ("", "*", ".*") else m)


def _is_group(item) -> bool:
    return isinstance(item, dict) and "hooks" in item


def _merge_lists(base: list, incoming: list, *, hook_event: bool | None = None) -> list:
    if hook_event is None:
        hook_event = any(_is_group(v) for v in (*base, *incoming))
    out = list(base)
    index = {normalize_scope(v) or identity(v): i for i, v in enumerate(out)}
    for item in incoming:
        key = normalize_scope(item) or identity(item)
        if key in index:
            existing = out[index[key]]
            if isinstance(existing, dict) and isinstance(item, dict):
                out[index[key]] = merge(existing, item, hook_event=hook_event)
            else:
                out[index[key]] = item
        else:
            index[key] = len(out)
            out.append(item)
    if hook_event:
        out = [_flatten_group(v) if _is_group(v) else v for v in out]
    return out


def _flatten_group(group: dict) -> dict:
    if group.get("matcher") in ("", "*", ".*"):
        return {k: v for k, v in group.items() if k != "matcher"}
    return group


def merge(base: dict, fragment: dict, *, hook_event: bool | None = None) -> dict:
    out = dict(base)
    for key, value in fragment.items():
        current = out.get(key)
        if key == "args" and isinstance(current, list) and isinstance(value, list):
            out[key] = value
        elif isinstance(current, dict) and isinstance(value, dict):
            out[key] = merge(current, value)
        elif isinstance(current, list) and isinstance(value, list):
            out[key] = _merge_lists(current, value, hook_event=hook_event)
        else:
            out[key] = value
    return out


def _unmerge_lists(base: list, incoming: list) -> list:
    hook_event = any(_is_group(v) for v in (*base, *incoming))
    out = list(base)
    for item in incoming:
        scope = normalize_scope(item) if hook_event else None
        if scope is not None:
            for i in range(len(out) - 1, -1, -1):
                if normalize_scope(out[i]) != scope:
                    continue
                pruned = unmerge_group(out[i], item)
                if "hooks" in pruned:
                    out[i] = pruned
                else:
                    del out[i]
            continue
        key = identity(item)
        for i, existing in enumerate(out):
            if identity(existing) != key:
                continue
            if _is_group(existing) and _is_group(item):
                pruned = unmerge(existing, item)
                if not pruned.get("hooks"):
                    del out[i]
                else:
                    out[i] = pruned
            else:
                del out[i]
            break
    return out


def unmerge_group(existing: dict, fragment_group: dict) -> dict:
    keys = {identity(h) for h in fragment_group.get("hooks", [])}
    hooks = [h for h in existing.get("hooks", []) if identity(h) not in keys]
    out = dict(existing)
    if hooks:
        out["hooks"] = hooks
    else:
        out.pop("hooks", None)
    return out


def unmerge(base: dict, fragment: dict) -> dict:
    out = dict(base)
    for key, value in fragment.items():
        if key not in out:
            continue
        current = out[key]
        if isinstance(current, dict) and isinstance(value, dict):
            pruned = unmerge(current, value)
            if pruned:
                out[key] = pruned
            else:
                del out[key]
        elif isinstance(current, list) and isinstance(value, list):
            pruned_list = _unmerge_lists(current, value)
            if pruned_list:
                out[key] = pruned_list
            else:
                del out[key]
        elif current == value:
            del out[key]
    if (
        "version" in fragment
        and "version" in base
        and "version" not in out
        and isinstance(out.get("hooks"), dict)
        and out["hooks"]
    ):
        out = {"version": base["version"], **out}
    return out


def additions(base: dict, fragment: dict) -> dict:
    out: dict = {}
    for key, value in fragment.items():
        if key not in base:
            out[key] = json.loads(json.dumps(value))
            continue
        current = base[key]
        if isinstance(current, dict) and isinstance(value, dict):
            child = additions(current, value)
        elif isinstance(current, list) and isinstance(value, list):
            child = _list_additions(current, value)
        elif current == value:
            child = None
        else:
            child = value
        if child not in (None, {}, []):
            out[key] = child
    return out


def remove_shared(fragment: dict, shared: list[dict]) -> dict:
    if not shared:
        return fragment
    out: dict = {}
    for key, value in fragment.items():
        peers = [item[key] for item in shared if key in item]
        if not peers:
            out[key] = value
            continue
        current = value
        if isinstance(current, dict) and all(isinstance(peer, dict) for peer in peers):
            child = remove_shared(current, peers)
        elif isinstance(current, list) and all(isinstance(peer, list) for peer in peers):
            child = _remove_shared_list(current, peers)
        elif any(current == peer for peer in peers):
            child = None
        else:
            child = current
        if child not in (None, {}, []):
            out[key] = child
    return out


def _remove_shared_list(base: list, peers: list[list]) -> list:
    all_peers = [item for peer in peers for item in peer]
    hook_event = any(_is_group(v) for v in (*base, *all_peers))
    if not hook_event:
        shared_ids = {identity(item) for item in all_peers}
        return [item for item in base if identity(item) not in shared_ids]
    out: list = []
    for group in base:
        scope = normalize_scope(group)
        if scope is None:
            if identity(group) not in {identity(item) for item in all_peers}:
                out.append(group)
            continue
        shared_hooks = {
            identity(hook)
            for peer in all_peers
            if normalize_scope(peer) == scope
            for hook in peer.get("hooks", [])
        }
        hooks = [hook for hook in group.get("hooks", []) if identity(hook) not in shared_hooks]
        if hooks:
            updated = dict(group)
            updated["hooks"] = hooks
            out.append(updated)
    return out


def _list_additions(base: list, incoming: list) -> list:
    hook_event = any(_is_group(v) for v in (*base, *incoming))
    if not hook_event:
        existing = {identity(item) for item in base}
        return [item for item in incoming if identity(item) not in existing]
    out: list = []
    for item in incoming:
        scope = normalize_scope(item)
        if scope is None:
            if identity(item) not in {identity(v) for v in base}:
                out.append(item)
            continue
        groups = [v for v in base if normalize_scope(v) == scope]
        existing_hooks = {
            identity(hook)
            for group in groups
            for hook in group.get("hooks", [])
        }
        hooks = [hook for hook in item.get("hooks", []) if identity(hook) not in existing_hooks]
        if hooks:
            group = dict(item)
            group["hooks"] = hooks
            out.append(group)
    return out


def dumps(settings: dict) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
