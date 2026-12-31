from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class LaunchOptions:
    system_prompt: str | None = None
    settings: Mapping[str, object] | None = None


@dataclass(frozen=True)
class LaunchConfiguration:
    claude: LaunchOptions
    chatgpt: LaunchOptions
    # None reads the optional project starter; existing config.py files still work.
    antigravity: LaunchOptions | None = None


__all__ = ["LaunchConfiguration", "LaunchOptions"]
