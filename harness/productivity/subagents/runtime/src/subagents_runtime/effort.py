
EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
_CLAUDE = ("low", "medium", "high", "xhigh", "max")
_CODEX = ("low", "medium", "high", "xhigh", "max", "ultra")

_MODEL_EFFORTS = {
    "gpt-6.1-sol": _CODEX,
    "gpt-6-astra": _CODEX,
    "gpt-6-sol": _CODEX,
    "gpt-6-luna": _CODEX[:-1],
    "gpt-5.6-sol": _CODEX,
    "gpt-5.6-terra": _CODEX,
    "gpt-5.6-luna": _CODEX[:-1],
    "claude-fable-5-2": _CLAUDE,
    "claude-fable-5": _CLAUDE,
    "claude-opus-5-5": _CLAUDE,
    "claude-opus-5": _CLAUDE,
    "claude-sonnet-5-5": _CLAUDE,
    "claude-sonnet-5": _CLAUDE,
    "claude-haiku-5-5": _CLAUDE,
    "claude-opus-4-8": _CLAUDE,
    "claude-opus-4-7": _CLAUDE,
    "claude-opus-4-6": ("low", "medium", "high", "max"),
    "claude-sonnet-4-6": ("low", "medium", "high", "max"),
    "claude-opus-4-5": (),
    "claude-opus-4-1": (),
    "claude-opus-4": (),
    "claude-sonnet-4-5": (),
    "claude-sonnet-4": (),
    "claude-haiku-4-5": (),
}


def resolve_effort(provider: str, model: str | None, effort: str | None) -> str | None:
    if effort is None:
        return None
    if provider == "pi":
        return effort
    supported = _MODEL_EFFORTS.get(model)
    if supported is None and model is not None:
        supported = next((levels for name, levels in _MODEL_EFFORTS.items()
                          if model.startswith(name + "-")), None)
    if supported is None:
        supported = _CLAUDE if provider == "claude" else EFFORT_LEVELS
    if not supported:
        return None
    requested = EFFORT_LEVELS.index(effort)
    return min(supported, key=lambda level: (
        abs(EFFORT_LEVELS.index(level) - requested), EFFORT_LEVELS.index(level)
    ))
