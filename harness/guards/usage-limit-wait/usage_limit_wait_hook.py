#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple
from urllib import error as urlerror
from urllib import request as urlrequest

CLAUDE = "claude"
CHATGPT = "chatgpt"

PROVIDER = CLAUDE

PRODUCT = {CLAUDE: "Claude", CHATGPT: "Codex"}
NOTIFIER = {CLAUDE: "Claude Code", CHATGPT: "Codex"}

FALSEY = ("", "0", "false", "no", "off")

GRACE_SECONDS = 120.0

MIN_SLEEP_SECONDS = 5.0

CLI_MIN_POLL_SECONDS = 300.0

RELAXED_PERCENT = 90.0
ALERT_CACHE_TTL = 30.0

BLOCKED_CACHE_TTL = 15.0

NOTICE_TTL = 86400.0

DEFAULTS = {
    "THRESHOLD": 98.0,
    "WARN": RELAXED_PERCENT,
    "MAX_WAIT": 604800.0,
    "POLL": 60.0,
    "CACHE_TTL": 300.0,
    "NOTIFY_EVERY": 600.0,
}

WINDOW_LABELS = {
    "session": "5-hour",
    "weekly_all": "weekly",
    "weekly_opus": "weekly Opus",
    "weekly_sonnet": "weekly Sonnet",
}


class Verdict(NamedTuple):
    blocked: bool
    reset_at: float | None
    kind: str | None


class Notice(NamedTuple):
    state: str
    kind: str | None
    percent: float
    reset_at: float | None



def provider_from_argv(argv: list[str]) -> str:
    for token in argv:
        if token == "--" + CHATGPT:
            return CHATGPT
        if token == "--" + CLAUDE:
            return CLAUDE
    return CLAUDE


def _env(name: str, default: str = "") -> str:
    return os.environ.get("USAGE_LIMIT_WAIT_" + name, default)


def _on(name: str) -> bool:
    return _env(name).strip().lower() not in FALSEY


def _off(name: str) -> bool:
    return _env(name).strip().lower() in FALSEY[1:]


def _number(name: str) -> float:
    try:
        return float(_env(name).strip())
    except (TypeError, ValueError):
        return DEFAULTS[name]


def _ignored_kinds() -> set[str]:
    return {part.strip().lower() for part in _env("IGNORE").split(",") if part.strip()}


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: Any) -> None:
    temporary = path.with_suffix(".tmp.%d" % os.getpid())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, ValueError):
        try:
            temporary.unlink()
        except OSError:
            pass



def claude_dir() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return Path(configured) if configured else Path.home() / ".claude"


def codex_dir() -> Path:
    configured = os.environ.get("CODEX_HOME")
    return Path(configured).expanduser() if configured else Path.home() / ".codex"


def config_dir() -> Path:
    return codex_dir() if PROVIDER == CHATGPT else claude_dir()



API_KEY_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
PROVIDER_ENV = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"

USAGE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "User-Agent": "claude-cli/2.1.233 (external, cli)",
    "anthropic-beta": "oauth-2025-04-20",
}


def third_party_session() -> bool:
    if PROVIDER != CLAUDE:
        return False
    if any(os.environ.get(name, "").strip() for name in API_KEY_ENV):
        return True
    return any(os.environ.get(name, "").strip().lower() not in FALSEY for name in PROVIDER_ENV)


def access_token() -> str | None:
    data = _read_json(claude_dir() / ".credentials.json") or {}
    oauth = data.get("claudeAiOauth")
    if isinstance(oauth, dict):
        token = oauth.get("accessToken")
        if isinstance(token, str) and token:
            return token
    return _keychain_token()


def _keychain_token() -> str | None:
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
            capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout.strip())
    except ValueError:
        return None
    oauth = payload.get("claudeAiOauth") if isinstance(payload, dict) else None
    token = oauth.get("accessToken") if isinstance(oauth, dict) else None
    return token if isinstance(token, str) and token else None


def fetch_claude_usage(token: str) -> dict[str, Any] | None:
    headers = dict(USAGE_HEADERS, Authorization="Bearer " + token)
    try:
        with urlrequest.urlopen(urlrequest.Request(USAGE_URL, headers=headers), timeout=10) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (urlerror.URLError, OSError, ValueError, TimeoutError):
        return None
    return payload if isinstance(payload, dict) else None


def _percent(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _iso_to_epoch(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def snapshot_from_api(payload: dict[str, Any]) -> dict[str, Any] | None:
    windows = []
    for entry in payload.get("limits") or []:
        if not isinstance(entry, dict):
            continue
        percent = _percent(entry.get("percent"))
        kind = entry.get("kind")
        if percent is None or not isinstance(kind, str):
            continue
        windows.append({"kind": kind, "percent": percent, "resets_at": _iso_to_epoch(entry.get("resets_at"))})

    if not windows:
        for key, kind in (("five_hour", "session"), ("seven_day", "weekly_all")):
            entry = payload.get(key)
            if not isinstance(entry, dict):
                continue
            percent = _percent(entry.get("utilization"))
            if percent is None:
                continue
            windows.append({"kind": kind, "percent": percent, "resets_at": _iso_to_epoch(entry.get("resets_at"))})

    if not windows:
        return None
    return {"source": "api", "windows": windows, "credits": _credits_from_api(payload)}


def _credits_from_api(payload: dict[str, Any]) -> dict[str, bool] | None:
    extra = payload.get("extra_usage")
    if not isinstance(extra, dict):
        return None
    return {
        "enabled": bool(extra.get("is_enabled")),
        "exhausted": bool(extra.get("spend_limit_reached")) or bool(extra.get("user_disabled")),
    }


CLI_SUBSCRIPTION = re.compile(r"using your subscription", re.IGNORECASE)
CLI_WINDOW = re.compile(
    r"Current\s+(session|week)[^:]*:\s*(\d+(?:\.\d+)?)\s*%\s*used"
    r"(?:[^A-Za-z0-9]*resets\s+([A-Za-z]{3})\s+(\d{1,2}),\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m))?",
    re.IGNORECASE,
)
CLI_KINDS = {"session": "session", "week": "weekly_all"}


def _cli_reset_epoch(month: str, day: str, hour: str, minute: str | None, meridiem: str, now: float) -> float | None:
    stamp = "%s %s %s:%s%s" % (month, day, hour, minute or "00", meridiem.lower())
    for year in (datetime.fromtimestamp(now).year, datetime.fromtimestamp(now).year + 1):
        try:
            parsed = datetime.strptime("%s %d" % (stamp, year), "%b %d %I:%M%p %Y")
        except ValueError:
            return None
        epoch = parsed.timestamp()
        if epoch >= now:
            return epoch
    return None


def snapshot_from_cli(text: str, now: float | None = None) -> dict[str, Any] | None:
    now = time.time() if now is None else now
    if not text or not CLI_SUBSCRIPTION.search(text):
        return None
    windows = []
    for match in CLI_WINDOW.finditer(text):
        window, percent, month, day, hour, minute, meridiem = match.groups()
        resets_at = None
        if month:
            resets_at = _cli_reset_epoch(month, day, hour, minute, meridiem, now)
        windows.append({
            "kind": CLI_KINDS.get(window.lower(), window.lower()),
            "percent": float(percent),
            "resets_at": resets_at,
        })
    if not windows:
        return None
    return {"source": "cli", "windows": windows, "credits": None}


def read_usage_via_cli(now: float | None = None) -> dict[str, Any] | None:
    if _off("FALLBACK"):
        return None
    executable = shutil.which("claude")
    if not executable:
        return None
    child_env = dict(
        os.environ,
        USAGE_LIMIT_WAIT_DISABLE="1",
        MSYS_NO_PATHCONV="1",
        MSYS2_ARG_CONV_EXCL="*",
    )
    try:
        result = subprocess.run(
            [executable, "-p", "/usage"],
            capture_output=True, text=True, timeout=90,
            stdin=subprocess.DEVNULL, env=child_env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return snapshot_from_cli(result.stdout, now=now)


def read_claude_snapshot(now: float) -> dict[str, Any] | None:
    token = access_token()
    snapshot = None
    if token:
        payload = fetch_claude_usage(token)
        if payload is not None:
            snapshot = snapshot_from_api(payload)
    if snapshot is None:
        snapshot = read_usage_via_cli(now=now)
    return snapshot



APP_SERVER_TIMEOUT = 20.0


def _app_server_messages() -> list[dict[str, Any]]:
    return [
        {
            "method": "initialize",
            "id": 1,
            "params": {"clientInfo": {"name": "usage-limit-wait", "version": "1.3.1"}},
        },
        {"method": "notifications/initialized"},
        {
            "method": "account/rateLimits/read",
            "id": 2,
            "params": {
                "supportsLunaReserve": False,
                "excludeResetCreditDetails": True,
            },
        },
    ]


def _send_message(process: "subprocess.Popen[str]", message: dict[str, Any]) -> None:
    if process.stdin is None:
        raise OSError("Codex app-server stdin is unavailable")
    process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
    process.stdin.flush()


def _read_response(
    lines: "queue.Queue[str | None]", request_id: int, deadline: float
) -> dict[str, Any] | None:
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            line = lines.get(timeout=remaining)
        except queue.Empty:
            return None
        if line is None:
            return None
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get("id") != request_id:
            continue
        value = message.get("result")
        return value if isinstance(value, dict) else None


def fetch_chatgpt_usage() -> dict[str, Any] | None:
    executable = shutil.which("codex")
    if not executable:
        return None
    child_env = dict(os.environ, USAGE_LIMIT_WAIT_DISABLE="1")
    process = None
    try:
        process = subprocess.Popen(
            [executable, "app-server", "--stdio"],
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=child_env,
        )
        lines: "queue.Queue[str | None]" = queue.Queue()

        def read_stdout() -> None:
            assert process is not None and process.stdout is not None
            try:
                for line in process.stdout:
                    lines.put(line)
            finally:
                lines.put(None)

        threading.Thread(target=read_stdout, daemon=True).start()
        messages = _app_server_messages()
        deadline = time.monotonic() + APP_SERVER_TIMEOUT
        _send_message(process, messages[0])
        if _read_response(lines, 1, deadline) is None:
            return None
        _send_message(process, messages[1])
        _send_message(process, messages[2])
        return _read_response(lines, 2, deadline)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.close()
                process.terminate()
                process.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                try:
                    process.kill()
                except OSError:
                    pass


def _bounded_percent(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 100 else None


def _epoch(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def snapshot_from_app_server(payload: dict[str, Any]) -> dict[str, Any] | None:
    limits = payload.get("rateLimits")
    if not isinstance(limits, dict):
        return None
    windows = []
    for field, kind in (("primary", "session"), ("secondary", "weekly_all")):
        raw = limits.get(field)
        if not isinstance(raw, dict):
            continue
        percent = _bounded_percent(raw.get("usedPercent"))
        if percent is None:
            continue
        windows.append({
            "kind": kind,
            "percent": percent,
            "resets_at": _epoch(raw.get("resetsAt")),
        })
    if not windows:
        return None

    raw_credits = limits.get("credits")
    credits = None
    if isinstance(raw_credits, dict):
        unlimited = raw_credits.get("unlimited") is True
        has_credits = raw_credits.get("hasCredits") is True
        try:
            positive_balance = float(raw_credits.get("balance") or 0) > 0
        except (TypeError, ValueError):
            positive_balance = False
        credits = {
            "enabled": unlimited or has_credits or positive_balance,
            "exhausted": not (unlimited or positive_balance),
        }
    ordinary_usage_allowed = payload.get("ordinaryUsageAllowed")
    if not isinstance(ordinary_usage_allowed, bool):
        ordinary_usage_allowed = None
    return {
        "source": "codex-app-server",
        "windows": windows,
        "credits": credits,
        "ordinary_usage_allowed": ordinary_usage_allowed,
    }


def read_chatgpt_snapshot(now: float) -> dict[str, Any] | None:
    payload = fetch_chatgpt_usage()
    return snapshot_from_app_server(payload) if payload is not None else None



def cache_path() -> Path:
    return config_dir() / ".usage-limit-wait.cache.json"


def cache_ttl(snapshot: dict[str, Any] | None) -> float:
    base = _number("CACHE_TTL")
    if snapshot is None:
        return base
    if snapshot.get("ordinary_usage_allowed") is False:
        return min(BLOCKED_CACHE_TTL, base)
    peak = max((window["percent"] for window in snapshot["windows"]), default=0.0)
    if peak >= _number("THRESHOLD"):
        return min(BLOCKED_CACHE_TTL, base)
    if peak >= _number("WARN"):
        return min(ALERT_CACHE_TTL, base)
    return base


def read_cache(now: float) -> dict[str, Any] | None:
    entry = _read_json(cache_path())
    if entry is None:
        return None
    fetched_at = entry.get("fetched_at")
    if not isinstance(fetched_at, (int, float)):
        return None
    snapshot = entry.get("snapshot")
    if snapshot is not None and not _looks_like_snapshot(snapshot):
        return None
    age = now - fetched_at
    if age < 0 or age > cache_ttl(snapshot):
        return None
    return entry


def _looks_like_snapshot(value: Any) -> bool:
    if not isinstance(value, dict) or not isinstance(value.get("windows"), list):
        return False
    return all(
        isinstance(window, dict)
        and isinstance(window.get("percent"), (int, float))
        and not isinstance(window.get("percent"), bool)
        for window in value["windows"]
    )


def write_cache(snapshot: dict[str, Any] | None, now: float) -> None:
    _write_json(cache_path(), {"fetched_at": now, "snapshot": snapshot})


def read_usage(force: bool = False, now: float | None = None) -> dict[str, Any] | None:
    now = time.time() if now is None else now
    if not force:
        cached = read_cache(now)
        if cached is not None:
            return cached.get("snapshot")

    if PROVIDER == CHATGPT:
        snapshot = read_chatgpt_snapshot(now)
    else:
        snapshot = read_claude_snapshot(now)

    write_cache(snapshot, now)
    return snapshot



def evaluate(snapshot: dict[str, Any] | None) -> Verdict:
    if snapshot is None:
        return Verdict(False, None, None)

    if _on("USE_CREDITS"):
        credits = snapshot.get("credits")
        if isinstance(credits, dict) and credits.get("enabled") and not credits.get("exhausted"):
            return Verdict(False, None, None)

    ignored = _ignored_kinds()
    available = [
        window for window in snapshot["windows"]
        if str(window.get("kind", "")).lower() not in ignored
    ]
    ordinary_usage_allowed = snapshot.get("ordinary_usage_allowed")
    if ordinary_usage_allowed is True:
        return Verdict(False, None, None)
    if ordinary_usage_allowed is False:
        blocked = available
    else:
        threshold = _number("THRESHOLD")
        blocked = [window for window in available if window["percent"] >= threshold]
    if not blocked:
        return Verdict(False, None, None)

    datable = [window for window in blocked if isinstance(window.get("resets_at"), (int, float))]
    if not datable:
        return Verdict(True, None, blocked[0].get("kind"))
    soonest = min(datable, key=lambda window: window["resets_at"])
    return Verdict(True, soonest["resets_at"], soonest.get("kind"))


def poll_interval(snapshot: dict[str, Any] | None) -> float:
    poll = max(_number("POLL"), MIN_SLEEP_SECONDS)
    if snapshot is not None and snapshot.get("source") == "cli":
        return max(poll, CLI_MIN_POLL_SECONDS)
    return poll


def wait_for_reset(
    snapshot: dict[str, Any] | None,
    now: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    refresh: Callable[[], dict[str, Any] | None] | None = None,
) -> tuple[float, str | None]:
    refresh = refresh or (lambda: read_usage(force=True, now=now()))
    started = now()
    deadline = started + _number("MAX_WAIT")
    verdict = evaluate(snapshot)
    waited_for = verdict.kind
    requires_explicit_recovery = (
        isinstance(snapshot, dict) and snapshot.get("ordinary_usage_allowed") is False
    )

    while verdict.blocked:
        if verdict.reset_at is None or verdict.reset_at > deadline:
            break
        remaining = deadline - now()
        if remaining <= 0:
            break
        until_reset = max(verdict.reset_at + GRACE_SECONDS - now(), MIN_SLEEP_SECONDS)
        sleep(min(until_reset, poll_interval(snapshot), remaining))
        refreshed = refresh()
        if refreshed is None:
            if now() < verdict.reset_at + GRACE_SECONDS:
                continue
            break
        if requires_explicit_recovery and refreshed.get("ordinary_usage_allowed") is not True:
            if refreshed.get("ordinary_usage_allowed") is False:
                snapshot = refreshed
                verdict = evaluate(refreshed)
                if verdict.blocked and verdict.kind:
                    waited_for = verdict.kind
                continue
            if now() < verdict.reset_at + GRACE_SECONDS:
                continue
            break
        snapshot = refreshed
        verdict = evaluate(refreshed)
        if verdict.blocked and verdict.kind:
            waited_for = verdict.kind

    return now() - started, waited_for


@contextmanager
def exclusive_wait_lock() -> Iterator[None]:
    path = config_dir() / ".usage-limit-wait.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + _number("MAX_WAIT")
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise
                    time.sleep(min(1.0, remaining))
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)



def assess(snapshot: dict[str, Any] | None, now: float) -> Notice | None:
    if snapshot is None:
        return None
    ignored = _ignored_kinds()
    windows = [
        window for window in snapshot["windows"]
        if str(window.get("kind", "")).lower() not in ignored
    ]
    if not windows:
        return None

    peak = max(windows, key=lambda window: window["percent"])
    verdict = evaluate(snapshot)
    window = next((item for item in windows if item.get("kind") == verdict.kind), peak)
    if verdict.blocked:
        if verdict.reset_at is None:
            return Notice("no-reset", verdict.kind, window["percent"], None)
        if verdict.reset_at - now > _number("MAX_WAIT"):
            return Notice("too-far", verdict.kind, window["percent"], verdict.reset_at)
        return Notice("waiting", verdict.kind, window["percent"], verdict.reset_at)

    if peak["percent"] < _number("THRESHOLD"):
        if peak["percent"] < _number("WARN"):
            return None
        return Notice("warn", peak.get("kind"), peak["percent"], peak.get("resets_at"))

    if snapshot.get("ordinary_usage_allowed") is True:
        return Notice("warn", peak.get("kind"), peak["percent"], peak.get("resets_at"))
    return Notice("credits", window.get("kind"), window["percent"], window.get("resets_at"))


def _clock(epoch: float) -> str:
    return time.strftime("%H:%M", time.localtime(epoch))


def notice_text(notice: Notice, now: float) -> str:
    product = PRODUCT[PROVIDER]
    kind_label = WINDOW_LABELS.get(notice.kind, notice.kind) if notice.kind else "usage"
    window = "%s window is %d%% used" % (kind_label, round(notice.percent))
    if notice.state == "warn":
        if notice.reset_at is None:
            return "%s usage: the %s. The session will pause here by itself if it runs out." % (product, window)
        return (
            "%s usage: the %s and resets at %s, in %s. The session will pause "
            "here by itself if it runs out." % (product, window, _clock(notice.reset_at),
                                                format_duration(notice.reset_at - now))
        )
    if notice.state == "waiting":
        if notice.reset_at is None:
            return "%s usage limit reached: the %s. Pausing until reset. Esc interrupts the wait." % (product, window)
        return (
            "%s usage limit reached: the %s. Pausing until %s, about %s, then "
            "carrying on by itself. Esc interrupts the wait."
            % (product, window, _clock(notice.reset_at), format_duration(notice.reset_at - now))
        )
    if notice.state == "credits":
        credits = "pay-as-you-go credits" if PROVIDER == CLAUDE else "usage credits"
        return (
            "%s usage limit reached: the %s. Not pausing -- USAGE_LIMIT_WAIT_USE_CREDITS "
            "is set, so this session keeps going on %s." % (product, window, credits)
        )
    if notice.state == "too-far":
        reset_duration = format_duration(notice.reset_at - now) if notice.reset_at is not None else "a long time"
        return (
            "%s usage limit reached: the %s and does not reset for %s, which is longer "
            "than USAGE_LIMIT_WAIT_MAX_WAIT. Not pausing."
            % (product, window, reset_duration)
        )
    return (
        "%s usage limit reached: the %s, and no reset time came back with it. "
        "Not pausing." % (product, window)
    )


def notices_path() -> Path:
    return config_dir() / ".usage-limit-wait.notices.json"


def announce_once(key: str, session_id: str, now: float, interval: float) -> bool:
    stored = _read_json(notices_path()) or {}
    sessions = stored.get("sessions")
    sessions = sessions if isinstance(sessions, dict) else {}
    sessions = {
        name: seen for name, seen in sessions.items()
        if isinstance(seen, dict)
        and any(isinstance(when, (int, float)) and now - when < NOTICE_TTL for when in seen.values())
    }
    seen = sessions.setdefault(session_id, {})
    last = seen.get(key)
    if isinstance(last, (int, float)) and 0 <= now - last < interval:
        return False
    seen[key] = now
    _write_json(notices_path(), {"sessions": sessions})
    return True


def desktop_notification(title: str, body: str) -> bool:
    if _off("OS_NOTIFICATION"):
        return False

    command = None
    child_env = None
    if sys.platform == "darwin":
        executable = shutil.which("osascript")
        if executable:
            command = [
                executable,
                "-e", "on run argv",
                "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                "-e", "end run",
                title, body,
            ]
    elif sys.platform == "win32":
        executable = shutil.which("powershell.exe") or shutil.which("powershell")
        if executable:
            script = (
                "$ErrorActionPreference='Stop';"
                "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,"
                "ContentType=WindowsRuntime]>$null;"
                "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,"
                "ContentType=WindowsRuntime]>$null;"
                "$title=[Security.SecurityElement]::Escape($env:USAGE_LIMIT_WAIT_NOTIFICATION_TITLE);"
                "$body=[Security.SecurityElement]::Escape($env:USAGE_LIMIT_WAIT_NOTIFICATION_BODY);"
                "$xml=New-Object Windows.Data.Xml.Dom.XmlDocument;"
                "$xml.LoadXml(\"<toast><visual><binding template='ToastGeneric'>\"+"
                "\"<text>$title</text><text>$body</text></binding></visual></toast>\");"
                "$toast=New-Object Windows.UI.Notifications.ToastNotification $xml;"
                "$appId=(Get-StartApps|Where-Object {$_.AppID -like "
                "'*\\WindowsPowerShell\\v1.0\\powershell.exe'}|"
                "Select-Object -First 1 -ExpandProperty AppID);"
                "if(-not $appId){$appId='Microsoft.PowerShell'};"
                "[Windows.UI.Notifications.ToastNotificationManager]::"
                "CreateToastNotifier($appId).Show($toast)"
            )
            command = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]
            child_env = dict(
                os.environ,
                USAGE_LIMIT_WAIT_NOTIFICATION_TITLE=title,
                USAGE_LIMIT_WAIT_NOTIFICATION_BODY=body,
            )
    else:
        executable = shutil.which("notify-send")
        if executable:
            command = [executable, "--app-name=" + NOTIFIER[PROVIDER], title, body]

    if command is None:
        return False
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=10, env=child_env,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0



def format_duration(seconds: float | int) -> str:
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return "%dh%02dm" % (hours, minutes)
    if minutes:
        return "%dm%02ds" % (minutes, seconds)
    return "%ds" % seconds


def run(session_id: str = "", now: float | None = None) -> dict[str, str] | None:
    now = time.time() if now is None else now
    snapshot = read_usage(now=now)
    notice = assess(snapshot, now)
    if notice is None:
        return None

    if notice.state != "waiting":
        key = "%s:%s" % (notice.state, notice.kind or "")
        if not announce_once(key, session_id, now, _number("NOTIFY_EVERY")):
            return None
        return {"systemMessage": notice_text(notice, now)}

    notifier = NOTIFIER[PROVIDER]
    if PROVIDER == CHATGPT:
        with exclusive_wait_lock():
            snapshot = read_usage(force=True)
            current = time.time()
            notice = assess(snapshot, current)
            if notice is None or notice.state != "waiting":
                return None
            desktop_notification(notifier + " paused", notice_text(notice, current))
            waited, kind = wait_for_reset(snapshot)
    else:
        desktop_notification(notifier + " paused", notice_text(notice, now))
        waited, kind = wait_for_reset(snapshot)

    if waited < 1:
        return None
    label = WINDOW_LABELS.get(kind, kind) if kind else "usage"
    duration = format_duration(waited)
    desktop_notification(
        notifier + " resumed", "Waited %s for the %s limit to reset" % (duration, label),
    )
    return {
        "systemMessage": "usage-limit-wait: waited %s for the %s limit to reset."
                         % (duration, label),
    }


def hook_input() -> dict[str, Any]:
    try:
        raw = sys.stdin.read()
    except (OSError, ValueError):
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def main(argv: list[str] | None = None) -> int:
    global PROVIDER
    argv = sys.argv[1:] if argv is None else argv
    PROVIDER = provider_from_argv(argv)
    event = hook_input()
    try:
        if _on("DISABLE") or third_party_session():
            return 0
        if "--notify" in argv:
            return 0
        payload = run(str(event.get("session_id") or ""))
    except Exception:
        return 0
    if payload:
        print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
