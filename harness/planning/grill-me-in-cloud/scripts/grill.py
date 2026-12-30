"""Portable five-command CLI for Grill Me in Cloud interviews."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
import json
import mimetypes
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

DEFAULT_GRILL_URL = "https://grill-me-in-cloud.vercel.app"
SCHEMA_VERSION = 1
MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_VIDEO_BYTES = 20 * 1024 * 1024
MAX_ROUND_BYTES = 50 * 1024 * 1024
MAX_ASSETS = 30
DEFAULT_WAIT_TIMEOUT = 1800.0
DEFAULT_POLL_INTERVAL = 2.0
DEFAULT_MAX_POLL_INTERVAL = 5.0
REQUEST_TIMEOUT = 15.0
STATUS_REQUEST_TIMEOUT = 10.0

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_TIMEOUT = 10
EXIT_SUPERSEDED = 11
EXIT_FINISHED = 12
EXIT_NOT_FOUND = 13
EXIT_AUTH_ERROR = 14
EXIT_CONFLICT = 15
EXIT_DOWNLOAD_ERROR = 16
EXIT_INTERRUPTED = 130

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)

MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}


class CliError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "error",
        exit_code: int = EXIT_ERROR,
        details: object | None = None,
        extra: dict | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.exit_code = exit_code
        self.details = details
        self.extra = extra or {}


class RoundError(CliError):
    def __init__(self, message: str):
        super().__init__(message, code="validation_error", exit_code=EXIT_ERROR)


class HostedError(CliError):
    def __init__(
        self,
        message: str,
        code: str = "hosted_error",
        status: int | None = None,
        details: object | None = None,
    ):
        if status in {401, 429} or code in {"unauthorized", "invalid_access_code", "too_many_attempts"}:
            exit_code = EXIT_AUTH_ERROR
        elif status == 404 or code.endswith("_not_found"):
            exit_code = EXIT_NOT_FOUND
        elif status == 409:
            exit_code = EXIT_CONFLICT
        else:
            exit_code = EXIT_ERROR
        super().__init__(message, code=code, exit_code=exit_code, details=details)
        self.status = status

    @property
    def retryable(self) -> bool:
        if self.code in {"missing_configuration", "foreign_url", "redirect_blocked"}:
            return False
        if self.status is None or self.code in {"network_error", "upload_failed"}:
            return True
        return self.status >= 500 or self.status in {408, 429}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def atomic_write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".grill-", suffix=".tmp")
    try:
        if isinstance(content, bytes):
            with os.fdopen(descriptor, mode) as handle:
                handle.write(content)
        else:
            with os.fdopen(descriptor, mode, encoding="utf-8", newline="\n") as handle:
                handle.write(content)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def project_identity(project: Path, home: Path | None = None) -> dict[str, str]:
    """Return stable display metadata without publishing the user's home directory."""
    resolved = project.expanduser().resolve()
    resolved_home = (home or Path.home()).expanduser().resolve()
    try:
        relative = resolved.relative_to(resolved_home)
        display_path = "~" if not relative.parts else str(Path("~") / relative)
    except ValueError:
        display_path = str(resolved)
    return {"name": resolved.name or resolved.anchor, "path": display_path}


def user_config_path() -> Path:
    override = os.environ.get("HARNESS_STATE_DIR")
    return (Path(override).expanduser() if override else Path.home() / ".harness") / "config.json"


def default_state_root() -> Path:
    override = os.environ.get("HARNESS_STATE_DIR")
    if override:
        return (Path(override).expanduser() / "grill").resolve()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return (Path(os.environ["LOCALAPPDATA"]) / "harness" / "grill").resolve()
    return (Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "harness" / "grill").resolve()


def grill_section(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise CliError(f"Invalid Harness config at {path}: {error}", code="invalid_configuration") from error
    if not isinstance(config, dict) or config.get("version") != 1:
        raise CliError(f"Harness config at {path} must be a version-1 JSON object", code="invalid_configuration")
    section = config.get("grill", {})
    if not isinstance(section, dict):
        raise CliError(f"Harness config at {path}: grill must be an object", code="invalid_configuration")
    return section


def normalize_origin(origin: str) -> str:
    if not isinstance(origin, str):
        raise CliError("Hosted grill URL must be a string", code="invalid_configuration")
    parsed = urllib.parse.urlsplit(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
        or origin.endswith("/")
    ):
        raise CliError(
            "Hosted grill URL must be an HTTP(S) origin without a path or trailing slash",
            code="invalid_configuration",
        )
    return origin


def _origin_tuple(url: str) -> tuple[str, str, int]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    return (scheme, host, port)


@dataclass(frozen=True)
class ParsedRef:
    kind: str  # "interview" | "legacy"
    value: str  # canonical UUID or provider:session_id


def parse_interview_ref(raw: str, trusted_origin: str) -> ParsedRef:
    """Parse an interview UUID, legacy provider:session_id alias, or trusted board URL."""
    trimmed = raw.strip()
    if not trimmed:
        raise CliError("Interview ID or board URL is required.", code="invalid_reference")

    if "://" in trimmed:
        parsed = urllib.parse.urlsplit(trimmed)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise CliError(
                f"Unsupported board URL. Expected an HTTP(S) URL on {trusted_origin}.",
                code="foreign_url",
            )
        if _origin_tuple(trimmed) != _origin_tuple(trusted_origin):
            raise CliError(
                f"Refusing to use board URL on untrusted origin '{parsed.scheme}://{parsed.netloc}'. "
                f"Configured board origin is '{trusted_origin}'.",
                code="foreign_url",
            )
        if parsed.username or parsed.password:
            raise CliError("Board URL must not include embedded credentials.", code="foreign_url")
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        interview_values = query.get("interview")
        if interview_values:
            candidate = interview_values[0].strip()
            if UUID_RE.fullmatch(candidate):
                return ParsedRef("interview", candidate.lower())
            raise CliError("Board URL has an invalid interview UUID.", code="invalid_reference")
        session_values = query.get("session")
        if session_values:
            candidate = session_values[0].strip()
            sep = candidate.find(":")
            if sep > 0 and sep < len(candidate) - 1:
                return ParsedRef("legacy", candidate)
            raise CliError("Board URL has an invalid legacy session reference.", code="invalid_reference")
        raise CliError(
            "Board URL must include ?interview=<uuid> or ?session=<provider>:<session_id>.",
            code="invalid_reference",
        )

    if UUID_RE.fullmatch(trimmed):
        return ParsedRef("interview", trimmed.lower())

    sep = trimmed.find(":")
    if sep > 0 and sep < len(trimmed) - 1:
        provider = trimmed[:sep].strip()
        session_id = trimmed[sep + 1 :]
        if provider and session_id and not any(ch.isspace() for ch in provider):
            return ParsedRef("legacy", f"{provider}:{session_id}")

    raise CliError(
        "Expected an interview UUID, legacy <provider>:<session_id>, or board URL on the configured origin.",
        code="invalid_reference",
    )


def validate_round(data: object, source_label: str = "round.json") -> dict:
    if not isinstance(data, dict):
        raise RoundError(f"{source_label}: round must be a JSON object")
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        raise RoundError(f"{source_label}: questions must be a nonempty array")
    ids: set[str] = set()
    for question in questions:
        if not isinstance(question, dict):
            raise RoundError(f"{source_label}: each question must be an object")
        qid = question.get("id")
        if not isinstance(qid, str) or not re.fullmatch(r"Q[1-9][0-9]*", qid) or qid in ids:
            raise RoundError(f"{source_label}: question IDs must be unique Q1, Q2, ... identifiers")
        ids.add(qid)
        for field in ("question", "explanation_html"):
            if not isinstance(question.get(field), str) or not question[field].strip():
                raise RoundError(f"{source_label} ({qid}): {field} must be nonempty text")
        discover_diagrams(question["explanation_html"], context_label=f"{source_label} ({qid})")
        if "init_js" in question and question["init_js"] is not None and not isinstance(question["init_js"], str):
            raise RoundError(f"{source_label} ({qid}): init_js must be text")
        options = question.get("options")
        if not isinstance(options, list) or not 1 <= len(options) <= 4:
            raise RoundError(f"{source_label} ({qid}): provide 1-4 options")
        letters = "ABCD"[: len(options)]
        for letter, option in zip(letters, options):
            if not isinstance(option, dict) or option.get("letter") != letter:
                raise RoundError(f"{source_label} ({qid}): options must be labeled consecutively A-D")
            for field in ("label", "detail"):
                if not isinstance(option.get(field), str) or not option[field].strip():
                    raise RoundError(f"{source_label} ({qid} {letter}): {field} is required")
        if question.get("recommendation") not in letters:
            raise RoundError(f"{source_label} ({qid}): recommendation must name an available option")
    return data


class _DiagramParser(HTMLParser):
    def __init__(self, context_label: str = "round.json") -> None:
        super().__init__(convert_charrefs=True)
        self.context_label = context_label
        self.diagrams: list[dict[str, str]] = []
        self.ids: set[str] = set()
        self.stack: list[str] = []
        self.diagram: dict[str, str] | None = None
        self.sources = 0
        self.captions = 0
        self.part: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if "data-grill-diagram" in values:
            identity = values["data-grill-diagram"] or ""
            if (
                self.diagram is not None
                or tag != "figure"
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", identity)
                or identity in self.ids
            ):
                raise RoundError(
                    f"{self.context_label}: diagram figures need unique IDs starting with a letter "
                    "(up to 64 letters, digits, _ or -)"
                )
            self.ids.add(identity)
            self.diagram = {"id": identity, "source": "", "caption": ""}
            self.stack = []
            self.sources = self.captions = 0
            return
        if self.diagram is None:
            return
        if self.stack and self.stack[0] == "pre":
            raise RoundError(f"{self.context_label}: diagram pre.mermaid must contain escaped source text")
        if not self.stack and tag == "pre" and "mermaid" in (values.get("class") or "").split():
            self.sources += 1
            self.part = "source"
        elif not self.stack and tag == "figcaption":
            self.captions += 1
            self.part = "caption"
        elif not self.stack:
            self.part = None
        if tag not in {
            "area", "base", "br", "col", "embed", "hr", "img",
            "input", "link", "meta", "param", "source", "track", "wbr",
        }:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.diagram is None:
            return
        if tag == "figure" and not self.stack:
            diagram = self.diagram
            if (
                self.sources != 1
                or self.captions != 1
                or not diagram["source"].strip()
                or not diagram["caption"].strip()
            ):
                raise RoundError(
                    f"{self.context_label}: diagram {diagram['id']} needs one direct pre.mermaid "
                    "containing escaped source text and one nonempty figcaption"
                )
            self.diagrams.append(
                {key: value.replace("\r\n", "\n").replace("\r", "\n").strip() for key, value in diagram.items()}
            )
            self.diagram = None
        elif self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self.diagram is not None and self.stack and self.part:
            self.diagram[self.part] += data


def discover_diagrams(html: str, context_label: str = "round.json") -> list[dict[str, str]]:
    parser = _DiagramParser(context_label)
    parser.feed(html)
    parser.close()
    if parser.diagram is not None:
        raise RoundError(f"{context_label}: diagram figure must have a closing tag")
    return parser.diagrams


def _srcset_urls(value: str) -> list[str]:
    urls: list[str] = []
    index = 0
    while index < len(value):
        while index < len(value) and (value[index].isspace() or value[index] == ","):
            index += 1
        if index >= len(value):
            break
        start = index
        is_data = value[index : index + 5].lower() == "data:"
        while index < len(value) and not value[index].isspace() and (is_data or value[index] != ","):
            index += 1
        urls.append(value[start:index])
        while index < len(value) and value[index] != ",":
            index += 1
        if index < len(value):
            index += 1
    return urls


class _MediaReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name.lower(): value for name, value in attrs if value is not None}
        lowered = tag.lower()
        if lowered in {"img", "video", "source"} and values.get("src"):
            self.references.append(values["src"])
        if lowered == "video" and values.get("poster"):
            self.references.append(values["poster"])
        if lowered in {"img", "source"} and values.get("srcset"):
            self.references.extend(_srcset_urls(values["srcset"]))
        self.references.extend(
            value for name, value in values.items() if name != "srcset" and value.startswith("assets/")
        )


def discover_references(payload: dict) -> list[str]:
    references: list[str] = []
    seen: set[str] = set()
    for question in payload["questions"]:
        parser = _MediaReferences()
        parser.feed(question["explanation_html"])
        parser.close()
        for reference in parser.references:
            if reference not in seen:
                seen.add(reference)
                references.append(reference)
    return references


def _sniff_media(path: Path, declared: str) -> bool:
    with path.open("rb") as handle:
        sample = handle.read(4096)
    if declared == "video/mp4":
        return len(sample) >= 16 and sample[4:8] == b"ftyp" and sample[8:12] in {
            b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"iso8", b"iso9",
            b"mp41", b"mp42", b"avc1", b"M4V ", b"dash",
        }
    if declared == "video/webm":
        return sample.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in sample
    if declared == "image/png":
        return sample.startswith(b"\x89PNG\r\n\x1a\n")
    if declared == "image/jpeg":
        return sample.startswith(b"\xff\xd8\xff")
    if declared == "image/gif":
        return sample.startswith((b"GIF87a", b"GIF89a"))
    if declared == "image/webp":
        return len(sample) >= 12 and sample[:4] == b"RIFF" and sample[8:12] == b"WEBP"
    if declared == "image/avif":
        return len(sample) >= 16 and sample[4:8] == b"ftyp" and sample[8:12] in {b"avif", b"avis"}
    if declared == "image/svg+xml":
        try:
            return ET.parse(path).getroot().tag.rsplit("}", 1)[-1].lower() == "svg"
        except (ET.ParseError, OSError):
            return False
    return False


def validate_assets(
    payload: dict,
    assets_dir: Path,
    assets_prefix: str = "assets/",
    source_label: str = "round.json",
) -> list[dict]:
    root = assets_dir.resolve()
    manifest: list[dict] = []
    total = 0
    for reference in discover_references(payload):
        parsed = urllib.parse.urlsplit(reference)
        if parsed.scheme.lower() in {"http", "https", "data"}:
            continue
        if parsed.scheme or parsed.netloc or not reference.startswith(assets_prefix):
            raise RoundError(f"{source_label}: unsupported local asset reference '{reference}' (use '{assets_prefix}...')")
        relative = urllib.parse.unquote(parsed.path[len(assets_prefix) :])
        if not relative or parsed.query or parsed.fragment or Path(relative).is_absolute():
            raise RoundError(f"{source_label}: invalid local asset reference '{reference}'")
        candidate = (root / Path(relative)).resolve(strict=False)
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise RoundError(
                f"{source_label}: local asset '{reference}' is missing or escapes '{assets_dir}'"
            )
        media_type = MEDIA_TYPES.get(candidate.suffix.lower()) or mimetypes.guess_type(candidate.name)[0]
        if media_type and media_type.startswith("video/") and candidate.suffix.lower() not in {".mp4", ".webm"}:
            raise RoundError(f"{source_label}: video previews must use .mp4 or .webm: {reference}")
        if media_type not in MEDIA_TYPES.values() or not _sniff_media(candidate, media_type):
            raise RoundError(f"{source_label}: unsupported asset or media type mismatch: {reference}")
        size = candidate.stat().st_size
        is_video = media_type.startswith("video/")
        limit = MAX_VIDEO_BYTES if is_video else MAX_IMAGE_BYTES
        if not size or size > limit:
            kind = "Video" if is_video else "Image"
            raise RoundError(
                f"{source_label}: {kind} must be nonempty and at most {limit // (1024 * 1024)} MiB: {reference}"
            )
        total += size
        if total > MAX_ROUND_BYTES:
            raise RoundError(f"{source_label}: round assets exceed 50 MiB")
        if len(manifest) >= MAX_ASSETS:
            raise RoundError(f"{source_label}: round contains more than {MAX_ASSETS} local assets")
        digest = _sha256_file(candidate)
        manifest.append(
            {
                "reference": reference,
                "path": candidate,
                "media_type": media_type,
                "byte_size": size,
                "sha256": digest,
            }
        )
    return manifest


def prepare_video(source: Path, destination: Path, deadline: float) -> None:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RoundError(
            "Video previews require ffmpeg on PATH. Make the installed FFmpeg available and republish the round."
        )
    codec = (
        ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-crf", "32", "-b:v", "0", "-c:a", "libopus"]
        if source.suffix.lower() == ".webm"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-movflags", "+faststart"]
    )
    command = [
        executable, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-protocol_whitelist", "file,pipe", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1", "-sn", "-dn",
        "-vf", "scale=w='min(1280,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-fpsmax", "30", "-pix_fmt", "yuv420p", "-threads", "2", *codec, "-b:a", "128k", str(destination),
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=max(0.1, deadline - time.monotonic()),
            **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}),
        )
    except subprocess.TimeoutExpired as error:
        raise RoundError("Video preparation exceeded 60 seconds. Shorten or compress the clips and republish.") from error
    except OSError as error:
        raise RoundError(f"Cannot run the installed FFmpeg: {error}") from error
    if result.returncode:
        raise RoundError(
            f"FFmpeg could not prepare {source.name}. Check that the file is a playable video and FFmpeg supports its codecs."
        )
    if not destination.is_file() or not 0 < destination.stat().st_size <= MAX_VIDEO_BYTES:
        raise RoundError(
            f"Prepared video must be nonempty and at most 20 MiB: {source.name}. Shorten or compress it and republish."
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HostedError(
            f"The board redirected the request (HTTP {code}). Check grill.url.",
            code="redirect_blocked",
            status=code,
        )


class BoardClient:
    def __init__(self, origin: str, code: str, timeout: float = REQUEST_TIMEOUT):
        if not isinstance(code, str) or not re.fullmatch(r"\d{4}", code, flags=re.ASCII):
            raise CliError(
                "Configure a four-digit grill.code in .harness/config.local.json, ~/.harness/config.json, "
                "or HARNESS_GRILL_CODE.",
                code="invalid_configuration",
            )
        self.origin = normalize_origin(origin)
        self._code = code
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    @classmethod
    def from_environment(cls, project: Path | None = None) -> "BoardClient":
        local = grill_section(project / ".harness" / "config.local.json") if project else {}
        shared = grill_section(project / ".harness" / "config.json") if project else {}
        user = grill_section(user_config_path())
        origin = (
            local.get("url")
            or shared.get("url")
            or user.get("url")
            or os.environ.get("HARNESS_GRILL_URL")
            or DEFAULT_GRILL_URL
        )
        code = local.get("code") or user.get("code") or os.environ.get("HARNESS_GRILL_CODE", "")
        if not code:
            raise CliError(
                "grill.code is required in .harness/config.local.json or ~/.harness/config.json, "
                "or set HARNESS_GRILL_CODE. grill.url is an optional override of " + DEFAULT_GRILL_URL,
                code="missing_configuration",
            )
        if not isinstance(origin, str) or not isinstance(code, str):
            raise CliError("Hosted grill URL and code must be strings", code="invalid_configuration")
        return cls(origin, code)

    def request(
        self,
        method: str,
        path: str,
        body: object | None = None,
        *,
        idempotency_key: str | None = None,
        timeout: float | None = None,
    ) -> dict:
        headers = {"Authorization": f"Bearer {self._code}", "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        req = urllib.request.Request(self.origin + path, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HostedError:
            raise
        except urllib.error.HTTPError as error:
            raw = error.read(65536)
            try:
                payload = json.loads(raw.decode("utf-8"))
                detail = payload.get("error", {}) if isinstance(payload, dict) else {}
                message = detail.get("message") or f"HTTP {error.code}"
                code = detail.get("code") or "http_error"
                details = detail.get("details")
                raise HostedError(str(message), str(code), error.code, details=details) from None
            except (UnicodeError, json.JSONDecodeError, AttributeError):
                raise HostedError(f"Board request failed (HTTP {error.code}).", "http_error", error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise HostedError(f"Hosted board is unavailable: {error}", "network_error") from None

    def upload(self, target: dict, path: Path, media_type: str) -> None:
        req = urllib.request.Request(
            target["signed_url"],
            data=path.read_bytes(),
            method="PUT",
            headers={"Content-Type": media_type, "x-upsert": "false"},
        )
        try:
            with self._opener.open(req, timeout=60) as response:
                response.read()
        except HostedError as error:
            reference = target.get("reference", path.name)
            raise HostedError(f"Asset upload redirected for {reference}", "upload_failed", error.status) from None
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read(4096).decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                detail = {}
            if not isinstance(detail, dict):
                detail = {}
            duplicate = error.code == 409 or (
                error.code == 400
                and (
                    str(detail.get("statusCode")) == "409"
                    or detail.get("error") == "Duplicate"
                    or detail.get("code") in ("KeyAlreadyExists", "ResourceAlreadyExists")
                )
            )
            if not duplicate:
                storage_code = detail.get("code") or detail.get("error")
                reason = (
                    f" [{storage_code}]"
                    if isinstance(storage_code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", storage_code)
                    else ""
                )
                reference = target.get("reference", path.name)
                raise HostedError(
                    f"Asset upload failed ({error.code}) for {reference}{reason}", "upload_failed", error.code
                ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise HostedError(f"Asset upload failed: {error}", "upload_failed") from None

    def download_image(self, asset_id: str, destination: Path, expected_sha256: str | None = None) -> Path:
        try:
            canonical_id = str(uuid.UUID(asset_id))
        except ValueError as error:
            raise CliError(f"Invalid image asset ID: {asset_id}", code="download_error", exit_code=EXIT_DOWNLOAD_ERROR) from error

        if expected_sha256 and destination.is_file():
            try:
                existing = destination.read_bytes()
                if (
                    len(existing) <= MAX_IMAGE_BYTES
                    and existing.startswith(b"\x89PNG\r\n\x1a\n")
                    and hashlib.sha256(existing).hexdigest().lower() == expected_sha256.lower()
                ):
                    return destination
            except OSError:
                pass

        req = urllib.request.Request(
            f"{self.origin}/api/v1/assets/{canonical_id}",
            headers={"Authorization": f"Bearer {self._code}"},
        )
        last_error: str | None = None
        for attempt in range(3):
            try:
                with self._opener.open(req, timeout=20) as response:
                    data = response.read(MAX_IMAGE_BYTES + 1)
                    etag = response.headers.get("ETag", "").strip('"')
                    media_type = response.headers.get_content_type()
                if len(data) > MAX_IMAGE_BYTES:
                    raise CliError("Image exceeds the 6 MiB download limit.", code="download_error", exit_code=EXIT_DOWNLOAD_ERROR)
                if media_type != "image/png" or not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise CliError("The board did not return a PNG image.", code="download_error", exit_code=EXIT_DOWNLOAD_ERROR)
                actual = hashlib.sha256(data).hexdigest().lower()
                if etag and (not re.fullmatch(r"[a-f0-9]{64}", etag.lower()) or actual != etag.lower()):
                    last_error = "Image checksum did not match response ETag."
                elif expected_sha256 and actual != expected_sha256.lower():
                    last_error = "Image checksum did not match submission metadata."
                else:
                    atomic_write(destination, data)
                    return destination
            except CliError as error:
                if error.code == "redirect_blocked":
                    raise CliError(error.message, code="download_error", exit_code=EXIT_DOWNLOAD_ERROR) from None
                if attempt == 2:
                    raise
                last_error = error.message
            except urllib.error.HTTPError as error:
                if error.code in {401, 429}:
                    raise HostedError("Board authorization failed while downloading reviewed image.", "unauthorized", error.code) from None
                last_error = f"HTTP {error.code}"
                if error.code < 500 and error.code not in {408, 429}:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                last_error = str(error)
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))

        raise CliError(
            f"Failed to download reviewed image {canonical_id}: {last_error or 'unknown error'}. Retry wait/history.",
            code="download_error",
            exit_code=EXIT_DOWNLOAD_ERROR,
        )


class InterviewStore:
    def __init__(self, root: Path, project: Path):
        self.root = root.resolve()
        self.project = project.expanduser().resolve()
        if self.root.is_relative_to(self.project):
            raise CliError(
                f"Grill state directory '{self.root}' must be outside the project checkout '{self.project}'.",
                code="invalid_configuration",
            )
        self.root.mkdir(parents=True, exist_ok=True)

    def interview_dir(self, interview_id: str) -> Path:
        return self.root / "interviews" / interview_id.lower()

    def round_json_path(self, interview_id: str) -> Path:
        return self.interview_dir(interview_id) / "round.json"

    def assets_dir(self, interview_id: str) -> Path:
        return self.interview_dir(interview_id) / "assets"

    def state_path(self, interview_id: str) -> Path:
        return self.interview_dir(interview_id) / "state.json"

    def pending_dir(self, interview_id: str) -> Path:
        return self.interview_dir(interview_id) / "pending"

    def pending_file(self, interview_id: str) -> Path:
        return self.pending_dir(interview_id) / "current.json"

    def images_dir(self) -> Path:
        path = self.root / "images"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def ensure_workspace(self, interview_id: str) -> tuple[Path, Path]:
        directory = self.interview_dir(interview_id)
        assets = self.assets_dir(interview_id)
        directory.mkdir(parents=True, exist_ok=True)
        assets.mkdir(parents=True, exist_ok=True)
        return self.round_json_path(interview_id), assets

    def read_state(self, interview_id: str) -> dict:
        path = self.state_path(interview_id)
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {}

    def update_state(self, interview_id: str, **fields: object) -> dict:
        self.ensure_workspace(interview_id)
        current = self.read_state(interview_id)
        current["interview_id"] = interview_id.lower()
        for key, value in fields.items():
            if value is not None:
                current[key] = value
        atomic_write(self.state_path(interview_id), json.dumps(current, indent=2, ensure_ascii=True) + "\n")
        return current

    @contextmanager
    def lock_publish(self, interview_id: str):
        self.ensure_workspace(interview_id)
        lock_path = self.interview_dir(interview_id) / "publish.lock"
        with lock_path.open("a+b") as handle:
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                def _lock():
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

                def _unlock():
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                def _lock():
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

                def _unlock():
                    fcntl.flock(handle, fcntl.LOCK_UN)
            try:
                _lock()
            except OSError as error:
                raise CliError(
                    f"Another publish is already running for interview {interview_id}.",
                    code="publish_in_progress",
                    exit_code=EXIT_CONFLICT,
                ) from error
            try:
                yield
            finally:
                handle.seek(0)
                _unlock()


def _resolve_interview_id(client: BoardClient, ref: ParsedRef) -> tuple[str, dict | None]:
    if ref.kind == "interview":
        return ref.value, None
    data = client.request("GET", f"/api/v1/interviews/{urllib.parse.quote(ref.value, safe='')}")
    interview = data.get("interview") or {}
    interview_id = str(interview["id"]).lower()
    return interview_id, data


def _download_submission_images(
    client: BoardClient, store: InterviewStore, submission: dict
) -> tuple[list[dict], list[dict]]:
    downloaded: list[dict] = []
    failures: list[dict] = []
    images_dir = store.images_dir()
    for image in submission.get("images") or []:
        asset_id = str(image.get("asset_id") or "")
        expected_sha = image.get("sha256")
        destination = images_dir / f"{asset_id}.png"
        entry = {
            "asset_id": asset_id,
            "question_id": image.get("question_id"),
            "diagram_id": image.get("diagram_id"),
            "scene_revision": image.get("scene_revision"),
            "summary": image.get("summary"),
            "sha256": expected_sha,
        }
        try:
            local_path = client.download_image(asset_id, destination, expected_sha256=expected_sha)
            entry["local_path"] = str(local_path)
            downloaded.append(entry)
        except CliError as error:
            if error.exit_code == EXIT_AUTH_ERROR:
                raise
            entry["error"] = error.message
            failures.append(entry)
    return downloaded, failures


def _format_submission_lines(submission: dict, image_paths: dict[str, str], failures_by_id: dict[str, str]) -> list[str]:
    lines: list[str] = []
    answers = submission.get("answers") or []
    for entry in answers:
        qid = entry.get("question_id", "?")
        qtext = entry.get("question") or ""
        header = f"- {qid}: {qtext}" if qtext else f"- {qid}"
        lines.append(header)
        selected_opt = entry.get("selected_option")
        selected_label = entry.get("selected_label")
        selected_detail = entry.get("selected_detail")
        if selected_opt:
            choice_str = f"{selected_opt} — {selected_label}" if selected_label else selected_opt
            if selected_detail:
                choice_str += f" ({selected_detail})"
            lines.append(f"  Answer: {choice_str}")
        elif selected_label:
            lines.append(f"  Answer: {selected_label}")
        note = entry.get("note")
        if note:
            lines.append(f"  Note: {note}")
        for diagram in entry.get("diagram_feedback") or []:
            did = diagram.get("diagram_id", "?")
            summary = diagram.get("summary", "")
            asset_id = str(diagram.get("asset_id") or "")
            lines.append(f"  Diagram ({did}): {summary}")
            if asset_id in image_paths:
                lines.append(f"  Diagram image: {image_paths[asset_id]}")
            elif asset_id in failures_by_id:
                lines.append(f"  Diagram image ERROR ({asset_id}): {failures_by_id[asset_id]}")
    if not answers and submission.get("prompt"):
        lines.append(f"- Reviewed prompt: {submission['prompt']}")
    unanswered = submission.get("unanswered_question_ids") or []
    if unanswered:
        lines.append(f"Unanswered (still open): {', '.join(unanswered)}")
    notes = submission.get("notes")
    if notes:
        lines.append(f"Additional notes: {notes}")
    # Include any submission images not already attached under a specific answer.
    attached_ids = {
        str(d.get("asset_id") or "")
        for entry in answers
        for d in (entry.get("diagram_feedback") or [])
    }
    for asset_id, local_path in image_paths.items():
        if asset_id not in attached_ids:
            lines.append(f"Diagram image ({asset_id}): {local_path}")
    for asset_id, err in failures_by_id.items():
        if asset_id not in attached_ids:
            lines.append(f"Diagram image ERROR ({asset_id}): {err}")
    return lines


def cmd_start(args: argparse.Namespace) -> tuple[int, dict, list[str]]:
    title = (args.title or "").strip()
    if not title:
        raise CliError("Provide a human title with --title.", code="invalid_arguments")
    if len(title) > 200:
        raise CliError("Title must be at most 200 characters.", code="invalid_arguments")
    project_path = Path(args.project).expanduser().resolve() if args.project else Path.cwd().resolve()
    client = BoardClient.from_environment(project=project_path)
    store = InterviewStore(default_state_root(), project_path)
    proj = project_identity(project_path)
    provider = (args.provider if args.provider is not None else os.environ.get("HARNESS_GRILL_PROVIDER")) or None
    if isinstance(provider, str):
        provider = provider.strip() or None
    body: dict[str, object] = {"title": title, "project": proj}
    if provider:
        body["provider"] = provider
    created = client.request("POST", "/api/v1/interviews", body)
    interview = created["interview"]
    interview_id = str(interview["id"]).lower()
    url = str(created.get("url") or interview.get("url") or f"{client.origin}/?interview={interview_id}")
    round_json, assets_dir = store.ensure_workspace(interview_id)
    store.update_state(
        interview_id,
        title=interview.get("title") or title,
        provider=interview.get("provider") or provider,
        project=proj,
        url=url,
        rounds_published=0,
        last_published_round_id=None,
        last_published_round_number=None,
    )
    payload = {
        "ok": True,
        "interview_id": interview_id,
        "title": interview.get("title") or title,
        "provider": interview.get("provider"),
        "project": proj,
        "url": url,
        "round_json": str(round_json),
        "assets_dir": str(assets_dir),
        "assets_url_prefix": "assets/",
    }
    lines = [
        f"Interview: {interview_id}",
        f"Title: {payload['title']}",
        f"Project: {proj['name']} ({proj['path']})",
        f"URL: {url}",
        f"Round JSON: {round_json}",
        f"Assets directory: {assets_dir}",
        "Assets URL prefix: assets/",
    ]
    return EXIT_OK, payload, lines


def _draft_fingerprint(
    payload: dict,
    source_manifest: list[dict],
    title: str | None,
    provider: str | None,
    project: dict | None,
) -> str:
    data = {
        "payload": payload,
        "assets": [
            {"reference": item["reference"], "sha256": item["sha256"], "byte_size": item["byte_size"]}
            for item in source_manifest
        ],
        "title": title or "",
        "provider": provider or "",
        "project": project,
    }
    return hashlib.sha256(_canonical_json_bytes(data)).hexdigest()


def _stage_pending_publication(
    store: InterviewStore,
    interview_id: str,
    *,
    payload: dict,
    source_manifest: list[dict],
    draft_fp: str,
    expected_round_id: str | None,
    expected_submission_version: int | None,
    title: str | None,
    provider: str | None,
    project: dict | None,
) -> dict:
    pending_dir = store.pending_dir(interview_id)
    if pending_dir.exists():
        shutil.rmtree(pending_dir)
    assets_stage = pending_dir / "assets"
    assets_stage.mkdir(parents=True, exist_ok=True)
    publication_key = str(uuid.uuid4())
    staged_assets: list[dict] = []
    deadline = time.monotonic() + 60.0
    try:
        for index, item in enumerate(source_manifest):
            dest = assets_stage / f"asset-{index:03d}{item['path'].suffix.lower()}"
            if item["media_type"].startswith("video/"):
                prepare_video(item["path"], dest, deadline)
            else:
                shutil.copyfile(item["path"], dest)
            digest = _sha256_file(dest)
            staged_assets.append(
                {
                    "reference": item["reference"],
                    "media_type": item["media_type"],
                    "byte_size": dest.stat().st_size,
                    "sha256": digest,
                    "file": dest.name,
                }
            )
        if sum(item["byte_size"] for item in staged_assets) > MAX_ROUND_BYTES:
            raise RoundError("Prepared round assets exceed 50 MiB. Shorten or compress the clips and republish.")
    except BaseException:
        shutil.rmtree(pending_dir, ignore_errors=True)
        raise

    record = {
        "idempotency_key": publication_key,
        "draft_fingerprint": draft_fp,
        "expected_round_id": expected_round_id,
        "expected_submission_version": expected_submission_version,
        "title": title,
        "provider": provider,
        "project": project,
        "schema_version": SCHEMA_VERSION,
        "payload": payload,
        "assets": staged_assets,
        "publication_id": None,
        "stage": "staged",
    }
    atomic_write(store.pending_file(interview_id), json.dumps(record, ensure_ascii=True))
    return record


def cmd_publish(args: argparse.Namespace) -> tuple[int, dict, list[str]]:
    project_path = Path(args.project).expanduser().resolve() if args.project else Path.cwd().resolve()
    client = BoardClient.from_environment(project=project_path)
    store = InterviewStore(default_state_root(), project_path)
    ref = parse_interview_ref(args.interview, client.origin)
    interview_id, _ = _resolve_interview_id(client, ref)
    default_source, default_assets = store.ensure_workspace(interview_id)

    source_path = Path(args.source).expanduser().resolve() if args.source else default_source
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else default_assets

    if (args.after_round is None) != (args.after_version is None):
        raise CliError(
            "Provide both --after-round and --after-version together, or omit both.",
            code="invalid_arguments",
        )
    explicit_round_id: str | None = None
    explicit_version: int | None = None
    if args.after_round is not None:
        if not UUID_RE.fullmatch(args.after_round.strip()):
            raise CliError("--after-round must be a valid round UUID.", code="invalid_arguments")
        if args.after_version <= 0:
            raise CliError("--after-version must be a positive integer.", code="invalid_arguments")
        explicit_round_id = args.after_round.strip().lower()
        explicit_version = int(args.after_version)

    if source_path.is_symlink() or not source_path.is_file():
        raise RoundError(f"Round source file not found or not a regular file: {source_path}")
    try:
        raw_payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RoundError(f"{source_path}: invalid JSON ({error})") from error

    payload = validate_round(raw_payload, source_label=str(source_path))
    source_manifest = validate_assets(payload, assets_dir, "assets/", source_label=str(source_path))

    title = args.title.strip() if isinstance(args.title, str) and args.title.strip() else None
    provider = args.provider.strip() if isinstance(args.provider, str) and args.provider.strip() else None
    proj = project_identity(project_path)

    with store.lock_publish(interview_id):
        state = store.read_state(interview_id)
        draft_fp = _draft_fingerprint(payload, source_manifest, title, provider, proj)

        pending: dict | None = None
        pending_file = store.pending_file(interview_id)
        if pending_file.is_file():
            try:
                loaded = json.loads(pending_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    pending = loaded
            except (OSError, UnicodeError, json.JSONDecodeError):
                pending = None

        reuse_pending = False
        if pending is not None:
            same_draft = pending.get("draft_fingerprint") == draft_fp
            explicit_changed = explicit_round_id is not None and (
                pending.get("expected_round_id") != explicit_round_id
                or pending.get("expected_submission_version") != explicit_version
            )
            if same_draft and not explicit_changed:
                reuse_pending = True
            else:
                # If a prior commit was already sent and we lost the response, check before discarding!
                prior_pub_id = pending.get("publication_id")
                if prior_pub_id and pending.get("stage") == "committing":
                    try:
                        status_resp = client.request("GET", f"/api/v1/publications/{prior_pub_id}")
                        pub_info = status_resp.get("publication") or {}
                        if pub_info.get("status") == "committed":
                            shutil.rmtree(store.pending_dir(interview_id), ignore_errors=True)
                            committed_round = pub_info.get("committed_round_id")
                            if committed_round:
                                store.update_state(interview_id, last_published_round_id=committed_round)
                            raise CliError(
                                "The previous interrupted publish already committed on the board "
                                f"(round {committed_round}). Run `history` or `wait` before publishing a new edit.",
                                code="previous_attempt_committed",
                                exit_code=EXIT_CONFLICT,
                                details=pub_info,
                            )
                    except HostedError as error:
                        if error.status != 404:
                            raise
                shutil.rmtree(store.pending_dir(interview_id), ignore_errors=True)
                pending = None

        if not reuse_pending:
            if explicit_round_id is not None:
                expected_round_id = explicit_round_id
                expected_submission_version = explicit_version
            elif state.get("last_read_round_id") and state.get("last_read_submission_version"):
                expected_round_id = str(state["last_read_round_id"]).lower()
                expected_submission_version = int(state["last_read_submission_version"])
            elif state.get("rounds_published") == 0 and not state.get("last_published_round_id"):
                expected_round_id = None
                expected_submission_version = None
            else:
                # Fresh-machine recovery without prior local state: check whether the interview has any rounds yet.
                # NEVER silently pull latest_submission_version from the server!
                remote = client.request("GET", f"/api/v1/interviews/{urllib.parse.quote(interview_id, safe='')}")
                remote_interview = remote.get("interview") or {}
                if not remote_interview.get("active_round_id") and not (remote.get("rounds") or []):
                    expected_round_id = None
                    expected_submission_version = None
                else:
                    active_num = remote_interview.get("active_round_number")
                    active_id = remote_interview.get("active_round_id")
                    raise CliError(
                        f"Round {active_num} ({active_id}) is already active on this interview. "
                        "Read its submitted answers with `wait` or `history` (or pass --after-round and --after-version) "
                        "before publishing the next round.",
                        code="missing_precondition",
                        exit_code=EXIT_CONFLICT,
                        details={
                            "active_round_id": active_id,
                            "active_round_number": active_num,
                        },
                    )

            pending = _stage_pending_publication(
                store,
                interview_id,
                payload=payload,
                source_manifest=source_manifest,
                draft_fp=draft_fp,
                expected_round_id=expected_round_id,
                expected_submission_version=expected_submission_version,
                title=title,
                provider=provider,
                project=proj,
            )

        assert pending is not None
        request_body: dict[str, object] = {
            "expected_round_id": pending["expected_round_id"],
            "expected_submission_version": pending["expected_submission_version"],
            "schema_version": pending["schema_version"],
            "payload": pending["payload"],
            "assets": [{k: v for k, v in item.items() if k != "file"} for item in pending["assets"]],
        }
        if pending.get("title"):
            request_body["title"] = pending["title"]
        if pending.get("provider"):
            request_body["provider"] = pending["provider"]
        if pending.get("project"):
            request_body["project"] = pending["project"]

        key = str(pending["idempotency_key"])
        try:
            prepared = client.request(
                "POST",
                f"/api/v1/interviews/{urllib.parse.quote(interview_id, safe='')}/publications/prepare",
                request_body,
                idempotency_key=key,
            )
            publication = prepared["publication"]
            pending["publication_id"] = publication["id"]
            if publication.get("status") != "committed":
                pending["stage"] = "uploading"
                atomic_write(pending_file, json.dumps(pending, ensure_ascii=True))
                targets = {target["reference"]: target for target in prepared.get("upload_targets", [])}
                assets_stage = store.pending_dir(interview_id) / "assets"
                for asset in pending["assets"]:
                    target = targets.get(asset["reference"])
                    if target is not None:
                        client.upload(target, assets_stage / asset["file"], asset["media_type"])
            pending["stage"] = "committing"
            atomic_write(pending_file, json.dumps(pending, ensure_ascii=True))
            committed = client.request(
                "POST",
                f"/api/v1/publications/{publication['id']}/commit",
                {},
                idempotency_key=key,
            )
        except HostedError as error:
            # Clear pending only for non-retryable publication rejections (stale precondition, invalid payload, missing interview).
            # Keep pending on outages, upload failures, or auth issues so retrying preserves idempotency_key & precondition.
            if error.status in {404, 409, 422}:
                shutil.rmtree(store.pending_dir(interview_id), ignore_errors=True)
            if error.code == "stale_submission_version":
                details = error.details if isinstance(error.details, dict) else {}
                latest_v = details.get("latest_submission_version")
                active_rid = details.get("active_round_id")
                raise HostedError(
                    f"Newer answers (v{latest_v}) were submitted for round {active_rid}. "
                    f"Run `wait {interview_id} --round {active_rid}` to read v{latest_v} and reconsider before publishing.",
                    code="stale_submission_version",
                    status=409,
                    details=details,
                ) from None
            if error.code == "stale_predecessor":
                details = error.details if isinstance(error.details, dict) else {}
                active_rid = details.get("active_round_id")
                active_num = details.get("active_round_number")
                raise HostedError(
                    f"Interview already advanced to Round {active_num} ({active_rid}). "
                    f"Run `history {interview_id}` or `wait {interview_id} --round {active_rid}` before publishing.",
                    code="stale_predecessor",
                    status=409,
                    details=details,
                ) from None
            raise

        shutil.rmtree(store.pending_dir(interview_id), ignore_errors=True)
        question_count = len(pending["payload"]["questions"])
        round_id = str(committed["round_id"]).lower()
        round_number = int(committed["round_number"])
        url = str(committed["url"])
        # Clear last_read_* now that this round is newly active and awaits answers.
        updated_state = store.read_state(interview_id)
        updated_state.update(
            {
                "interview_id": interview_id,
                "url": url,
                "rounds_published": max(int(updated_state.get("rounds_published") or 0), round_number),
                "last_published_round_id": round_id,
                "last_published_round_number": round_number,
                "last_read_round_id": None,
                "last_read_submission_version": None,
                "last_read_submission_id": None,
            }
        )
        if title:
            updated_state["title"] = title
        if committed.get("provider"):
            updated_state["provider"] = committed["provider"]
        atomic_write(store.state_path(interview_id), json.dumps(updated_state, indent=2, ensure_ascii=True) + "\n")

    summary = f"Round {round_number} with {question_count} questions available at {url}"
    result = {
        "ok": True,
        "interview_id": interview_id,
        "round_id": round_id,
        "round_number": round_number,
        "question_count": question_count,
        "provider": committed.get("provider"),
        "url": url,
        "round_json": str(default_source),
        "assets_dir": str(default_assets),
        "assets_url_prefix": "assets/",
        "summary": summary,
    }
    lines = [
        summary,
        f"Interview: {interview_id}",
        f"Round ID: {round_id}",
    ]
    return EXIT_OK, result, lines


def _sleep_interruptible(seconds: float, stop_event: threading.Event) -> bool:
    """Sleep up to `seconds`, waking promptly on signal. Returns True if interrupted."""
    end = time.monotonic() + max(0.0, seconds)
    while not stop_event.is_set():
        remaining = end - time.monotonic()
        if remaining <= 0:
            return False
        stop_event.wait(min(0.2, remaining))
    return True


def cmd_wait(args: argparse.Namespace) -> tuple[int, dict, list[str]]:
    if args.timeout < 0:
        raise CliError("--timeout must be >= 0.", code="invalid_arguments")
    if args.poll_interval <= 0:
        raise CliError("--poll-interval must be > 0.", code="invalid_arguments")
    if args.max_poll_interval < args.poll_interval:
        raise CliError("--max-poll-interval must be >= --poll-interval.", code="invalid_arguments")
    if args.after_version < 0:
        raise CliError("--after-version must be >= 0.", code="invalid_arguments")

    project_path = Path(args.project).expanduser().resolve() if args.project else Path.cwd().resolve()
    client = BoardClient.from_environment(project=project_path)
    store = InterviewStore(default_state_root(), project_path)
    ref = parse_interview_ref(args.interview, client.origin)

    stop_event = threading.Event()

    def _handle_signal(_signum, _frame):
        stop_event.set()

    previous_sigint = signal.getsignal(signal.SIGINT)
    previous_sigterm = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None
    previous_sigbreak = signal.getsignal(signal.SIGBREAK) if hasattr(signal, "SIGBREAK") else None
    signal.signal(signal.SIGINT, _handle_signal)
    if previous_sigterm is not None:
        signal.signal(signal.SIGTERM, _handle_signal)
    if previous_sigbreak is not None:
        signal.signal(signal.SIGBREAK, _handle_signal)

    try:
        interview_id, remote_detail = _resolve_interview_id(client, ref)
        round_json, assets_dir = store.ensure_workspace(interview_id)
        state = store.read_state(interview_id)

        pinned_round_id: str | None = None
        if args.round:
            if not UUID_RE.fullmatch(args.round.strip()):
                raise CliError("--round must be a valid round UUID.", code="invalid_arguments")
            pinned_round_id = args.round.strip().lower()
        elif state.get("last_published_round_id"):
            pinned_round_id = str(state["last_published_round_id"]).lower()
        else:
            if remote_detail is None:
                remote_detail = client.request("GET", f"/api/v1/interviews/{urllib.parse.quote(interview_id, safe='')}")
            remote_interview = remote_detail.get("interview") or {}
            store.update_state(
                interview_id,
                title=remote_interview.get("title"),
                provider=remote_interview.get("provider"),
                url=remote_interview.get("url"),
                last_published_round_id=remote_interview.get("active_round_id"),
                last_published_round_number=remote_interview.get("active_round_number"),
            )
            if remote_interview.get("state") == "finished":
                raise CliError(
                    f"Interview {interview_id} is marked finished on the board.",
                    code="finished",
                    exit_code=EXIT_FINISHED,
                    extra={"interview_id": interview_id, "state": "finished"},
                )
            pinned_round_id = remote_interview.get("active_round_id")
            if not pinned_round_id:
                raise CliError(
                    f"Interview {interview_id} has no published rounds yet. Publish Round 1 first.",
                    code="no_rounds",
                    exit_code=EXIT_ERROR,
                    extra={"interview_id": interview_id, "state": "empty"},
                )
            pinned_round_id = str(pinned_round_id).lower()

        deadline = time.monotonic() + float(args.timeout)
        current_interval = float(args.poll_interval)
        transient_backoff = max(1.0, float(args.poll_interval))
        last_transient_error: str | None = None
        status_data: dict | None = None

        while True:
            if stop_event.is_set():
                raise CliError(
                    f"Interrupted while waiting for round {pinned_round_id}; board state is unchanged.",
                    code="interrupted",
                    exit_code=EXIT_INTERRUPTED,
                    extra={"interview_id": interview_id, "round_id": pinned_round_id, "state": "interrupted"},
                )

            remaining = deadline - time.monotonic()
            req_timeout = STATUS_REQUEST_TIMEOUT if args.timeout == 0 else max(1.0, min(STATUS_REQUEST_TIMEOUT, remaining + 0.5))
            try:
                status_data = client.request(
                    "GET",
                    f"/api/v1/rounds/{pinned_round_id}/status",
                    timeout=req_timeout,
                )
                last_transient_error = None
                transient_backoff = max(1.0, float(args.poll_interval))
            except HostedError as error:
                if error.status in {401, 429} or error.exit_code in {EXIT_AUTH_ERROR, EXIT_NOT_FOUND}:
                    raise
                if not error.retryable:
                    raise
                last_transient_error = error.message
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CliError(
                        f"Timed out after {args.timeout:g}s waiting for round {pinned_round_id} "
                        f"(last error: {last_transient_error}). Re-run wait to continue.",
                        code="timeout",
                        exit_code=EXIT_TIMEOUT,
                        extra={
                            "interview_id": interview_id,
                            "round_id": pinned_round_id,
                            "state": "timeout",
                            "last_error": last_transient_error,
                        },
                    ) from None
                delay = min(remaining, transient_backoff + random.uniform(0.0, min(0.5, transient_backoff * 0.2)))
                transient_backoff = min(30.0, transient_backoff * 2.0)
                if _sleep_interruptible(delay, stop_event):
                    raise CliError(
                        f"Interrupted while waiting for round {pinned_round_id}; board state is unchanged.",
                        code="interrupted",
                        exit_code=EXIT_INTERRUPTED,
                        extra={"interview_id": interview_id, "round_id": pinned_round_id, "state": "interrupted"},
                    ) from None
                continue

            status_interview_id = str(status_data.get("interview_id") or interview_id).lower()
            if status_interview_id != interview_id:
                raise CliError(
                    f"Round {pinned_round_id} belongs to interview {status_interview_id}, not {interview_id}.",
                    code="round_mismatch",
                    exit_code=EXIT_ERROR,
                )

            round_state = str(status_data.get("state") or "pending")
            submission_version = int(status_data.get("submission_version") or 0)
            round_number = int(status_data.get("round_number") or 0)

            if round_state == "finished" or status_data.get("finished"):
                raise CliError(
                    f"Interview {interview_id} was marked finished on the board (Round {round_number}).",
                    code="finished",
                    exit_code=EXIT_FINISHED,
                    extra={
                        "interview_id": interview_id,
                        "round_id": pinned_round_id,
                        "round_number": round_number,
                        "state": "finished",
                    },
                )

            if round_state == "superseded" or status_data.get("round_status") == "superseded":
                active_rid = status_data.get("active_round_id")
                active_num = status_data.get("active_round_number")
                raise CliError(
                    f"Round {round_number} ({pinned_round_id}) was superseded by Round {active_num} ({active_rid}). "
                    f"Run `history {interview_id}` or `wait {interview_id} --round {active_rid}`.",
                    code="superseded",
                    exit_code=EXIT_SUPERSEDED,
                    extra={
                        "interview_id": interview_id,
                        "round_id": pinned_round_id,
                        "round_number": round_number,
                        "active_round_id": active_rid,
                        "active_round_number": active_num,
                        "state": "superseded",
                    },
                )

            if round_state == "submitted" and submission_version > args.after_version:
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CliError(
                    f"Timed out after {args.timeout:g}s waiting for Round {round_number} ({pinned_round_id}); still pending. "
                    "Re-run wait to keep waiting.",
                    code="timeout",
                    exit_code=EXIT_TIMEOUT,
                    extra={
                        "interview_id": interview_id,
                        "round_id": pinned_round_id,
                        "round_number": round_number,
                        "submission_version": submission_version,
                        "state": "timeout",
                    },
                )

            delay = min(remaining, current_interval)
            current_interval = min(float(args.max_poll_interval), current_interval * 1.25)
            if _sleep_interruptible(delay, stop_event):
                raise CliError(
                    f"Interrupted while waiting for round {pinned_round_id}; board state is unchanged.",
                    code="interrupted",
                    exit_code=EXIT_INTERRUPTED,
                    extra={"interview_id": interview_id, "round_id": pinned_round_id, "state": "interrupted"},
                )

        assert status_data is not None
        submission_version = int(status_data["submission_version"])
        round_number = int(status_data["round_number"])
        sub_response = client.request(
            "GET",
            f"/api/v1/rounds/{pinned_round_id}/submissions/{submission_version}",
        )
        submission = sub_response["submission"]

        downloaded_images, download_failures = _download_submission_images(client, store, submission)
        image_paths = {item["asset_id"]: item["local_path"] for item in downloaded_images}
        failures_by_id = {item["asset_id"]: item["error"] for item in download_failures}

        store.update_state(
            interview_id,
            last_published_round_id=state.get("last_published_round_id") or pinned_round_id,
            last_published_round_number=state.get("last_published_round_number") or round_number,
            last_read_round_id=pinned_round_id,
            last_read_submission_version=submission["version"],
            last_read_submission_id=submission["id"],
        )

        # Attach local_path onto submission images and diagram_feedback entries for structured JSON callers.
        enriched_submission = json.loads(json.dumps(submission))
        for img in enriched_submission.get("images") or []:
            aid = str(img.get("asset_id") or "")
            if aid in image_paths:
                img["local_path"] = image_paths[aid]
            elif aid in failures_by_id:
                img["download_error"] = failures_by_id[aid]
        for ans in enriched_submission.get("answers") or []:
            for diag in ans.get("diagram_feedback") or []:
                aid = str(diag.get("asset_id") or "")
                if aid in image_paths:
                    diag["local_path"] = image_paths[aid]
                elif aid in failures_by_id:
                    diag["download_error"] = failures_by_id[aid]

        result = {
            "ok": not download_failures,
            "state": "download_error" if download_failures else "submitted",
            "interview_id": interview_id,
            "round_id": pinned_round_id,
            "round_number": round_number,
            "submission_id": submission["id"],
            "submission_version": submission["version"],
            "next_publish_args": ["--after-round", pinned_round_id, "--after-version", str(submission["version"])],
            "round_json": str(round_json),
            "assets_dir": str(assets_dir),
            "assets_url_prefix": "assets/",
            "submission": enriched_submission,
            "downloaded_images": downloaded_images,
            "download_failures": download_failures,
        }
        lines = [
            f"Submitted answers for Round {round_number} (v{submission['version']})",
            f"Interview: {interview_id}",
            f"Round ID: {pinned_round_id}",
            f"Precondition for next round: --after-round {pinned_round_id} --after-version {submission['version']}",
            f"Round JSON: {round_json}",
            f"Assets directory: {assets_dir}",
            "Assets URL prefix: assets/",
            "",
            *_format_submission_lines(submission, image_paths, failures_by_id),
        ]
        if download_failures:
            lines.append("")
            lines.append(
                f"ERROR: {len(download_failures)} reviewed diagram image(s) failed to download. "
                f"Retry `wait {interview_id} --round {pinned_round_id}` before publishing the next round."
            )
            return EXIT_DOWNLOAD_ERROR, result, lines
        return EXIT_OK, result, lines
    except KeyboardInterrupt:
        raise CliError(
            "Interrupted while waiting; board state is unchanged.",
            code="interrupted",
            exit_code=EXIT_INTERRUPTED,
            extra={"state": "interrupted"},
        ) from None
    finally:
        signal.signal(signal.SIGINT, previous_sigint)
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        if previous_sigbreak is not None:
            signal.signal(signal.SIGBREAK, previous_sigbreak)


def cmd_list(args: argparse.Namespace) -> tuple[int, dict, list[str]]:
    cwd_path = Path(args.cwd).expanduser().resolve() if args.cwd else Path.cwd().resolve()
    client = BoardClient.from_environment(project=cwd_path)
    params: list[tuple[str, str]] = []
    if args.project:
        candidate = Path(args.project).expanduser()
        if candidate.exists() and candidate.is_dir():
            project_filter = project_identity(candidate)["path"]
        else:
            project_filter = args.project.strip()
        if project_filter:
            params.append(("project", project_filter))
    params.append(("include_finished", "true" if args.include_finished else "false"))
    query = urllib.parse.urlencode(params)
    response = client.request("GET", f"/api/v1/interviews?{query}")
    interviews = response.get("interviews") or []
    result = {"ok": True, "interviews": interviews}
    if not interviews:
        return EXIT_OK, result, ["No interviews found."]
    lines: list[str] = []
    for item in interviews:
        project_label = item.get("project_name") or item.get("project_path") or "(no project)"
        title = item.get("title") or "(untitled)"
        round_num = item.get("active_round_number")
        round_label = f"Round {round_num}" if round_num is not None else "No rounds"
        state = item.get("state") or "unknown"
        version = int(item.get("latest_submission_version") or 0)
        state_detail = f"{state} (v{version})" if state == "submitted" and version else state
        provider = item.get("provider") or "generic"
        lines.append(
            f"- {item['id']} | {project_label} | {title} | {round_label} | {state_detail} | provider={provider} | {item['url']}"
        )
    return EXIT_OK, result, lines


def cmd_history(args: argparse.Namespace) -> tuple[int, dict, list[str]]:
    project_path = Path(args.project).expanduser().resolve() if args.project else Path.cwd().resolve()
    client = BoardClient.from_environment(project=project_path)
    store = InterviewStore(default_state_root(), project_path)
    ref = parse_interview_ref(args.interview, client.origin)
    query = "?include_html=true" if args.include_html else ""
    data = client.request("GET", f"/api/v1/interviews/{urllib.parse.quote(ref.value, safe='')}/history{query}")
    interview = data["interview"]
    rounds = data.get("rounds") or []
    interview_id = str(interview["id"]).lower()
    round_json, assets_dir = store.ensure_workspace(interview_id)

    active_round = next((r for r in rounds if r.get("status") == "active"), None)
    state_update: dict[str, object] = {
        "title": interview.get("title"),
        "provider": interview.get("provider"),
        "url": interview.get("url"),
        "rounds_published": len(rounds),
    }
    if active_round:
        state_update["last_published_round_id"] = active_round["id"]
        state_update["last_published_round_number"] = active_round["number"]
        latest_sub = active_round.get("latest_submission")
        if latest_sub:
            state_update["last_read_round_id"] = active_round["id"]
            state_update["last_read_submission_version"] = latest_sub["version"]
            state_update["last_read_submission_id"] = latest_sub["id"]
    store.update_state(interview_id, **state_update)

    all_downloaded: list[dict] = []
    all_failures: list[dict] = []
    image_paths: dict[str, str] = {}
    failures_by_id: dict[str, str] = {}
    if not args.no_download_images:
        seen_assets: set[str] = set()
        for r in rounds:
            latest = r.get("latest_submission")
            if not latest:
                continue
            unique_images = []
            for img in latest.get("images") or []:
                aid = str(img.get("asset_id") or "")
                if aid and aid not in seen_assets:
                    seen_assets.add(aid)
                    unique_images.append(img)
            if unique_images:
                dl, fl = _download_submission_images(client, store, {"images": unique_images})
                all_downloaded.extend(dl)
                all_failures.extend(fl)
                for item in dl:
                    image_paths[item["asset_id"]] = item["local_path"]
                for item in fl:
                    failures_by_id[item["asset_id"]] = item["error"]

    # Enrich JSON rounds with downloaded image paths.
    enriched_rounds = json.loads(json.dumps(rounds))
    for r in enriched_rounds:
        latest = r.get("latest_submission")
        if latest:
            for img in latest.get("images") or []:
                aid = str(img.get("asset_id") or "")
                if aid in image_paths:
                    img["local_path"] = image_paths[aid]
                elif aid in failures_by_id:
                    img["download_error"] = failures_by_id[aid]
            for ans in latest.get("answers") or []:
                for diag in ans.get("diagram_feedback") or []:
                    aid = str(diag.get("asset_id") or "")
                    if aid in image_paths:
                        diag["local_path"] = image_paths[aid]
                    elif aid in failures_by_id:
                        diag["download_error"] = failures_by_id[aid]

    project_label = interview.get("project_name") or interview.get("project_path") or "(no project)"
    lines = [
        f"Interview: {interview_id}",
        f"Title: {interview.get('title') or '(untitled)'}",
        f"Project: {project_label}",
        f"State: {interview.get('state')}",
        f"Provider: {interview.get('provider') or 'generic'}",
        f"URL: {interview.get('url')}",
        f"Round JSON: {round_json}",
        f"Assets directory: {assets_dir}",
        "Assets URL prefix: assets/",
    ]
    if active_round and active_round.get("latest_submission"):
        latest_v = active_round["latest_submission"]["version"]
        lines.append(f"Precondition for next round: --after-round {active_round['id']} --after-version {latest_v}")

    if not rounds:
        lines.append("")
        lines.append("No rounds published yet.")
    for r in rounds:
        lines.append("")
        lines.append(f"## Round {r['number']} ({r['id']}) [{r['status']}]")
        for q in r.get("questions") or []:
            lines.append(f"  {q['id']}: {q['question']} (recommended: {q['recommendation']})")
            for opt in q.get("options") or []:
                lines.append(f"    {opt['letter']}. {opt['label']} — {opt['detail']}")
        latest = r.get("latest_submission")
        if latest:
            lines.append(f"  Latest submission: v{latest['version']} ({latest.get('created_at', '')})")
            for sub_line in _format_submission_lines(latest, image_paths, failures_by_id):
                lines.append(f"  {sub_line}")
        else:
            lines.append("  No submission yet.")

    result = {
        "ok": not all_failures,
        "interview": interview,
        "rounds": enriched_rounds,
        "round_json": str(round_json),
        "assets_dir": str(assets_dir),
        "assets_url_prefix": "assets/",
        "downloaded_images": all_downloaded,
        "download_failures": all_failures,
    }
    if all_failures:
        lines.append("")
        lines.append(f"ERROR: {len(all_failures)} reviewed diagram image(s) failed to download. Retry `history`.")
        return EXIT_DOWNLOAD_ERROR, result, lines
    return EXIT_OK, result, lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grill.py",
        description="Portable five-command CLI for Grill Me in Cloud interviews.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Create a new interview and private working paths outside the checkout.")
    p_start.add_argument("--title", required=True, help="Human title for the interview.")
    p_start.add_argument("--provider", default=None, help="Optional display provider (e.g. antigravity, claude, codex, pi).")
    p_start.add_argument("--project", default=None, help="Project directory (defaults to current working directory).")
    p_start.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_pub = sub.add_parser("publish", help="Validate, prepare, upload media, and commit the authored round.")
    p_pub.add_argument("interview", help="Interview UUID, legacy provider:session_id, or trusted board URL.")
    p_pub.add_argument("--source", default=None, help="Override path to round JSON (defaults to interview round.json).")
    p_pub.add_argument("--assets-dir", default=None, help="Override path to round assets directory.")
    p_pub.add_argument("--after-round", default=None, help="Previous active round UUID actually read before authoring.")
    p_pub.add_argument("--after-version", type=int, default=None, help="Previous round submission version actually read.")
    p_pub.add_argument("--title", default=None, help="Optional updated interview title.")
    p_pub.add_argument("--provider", default=None, help="Optional display provider for this round.")
    p_pub.add_argument("--project", default=None, help="Project directory (defaults to current working directory).")
    p_pub.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_wait = sub.add_parser("wait", help="Return latest submitted answers immediately or wait quietly for a pinned round.")
    p_wait.add_argument("interview", help="Interview UUID, legacy provider:session_id, or trusted board URL.")
    p_wait.add_argument("--round", default=None, help="Specific round UUID to pin (defaults to last published or active round).")
    p_wait.add_argument("--after-version", type=int, default=0, help="Only return submissions newer than this version (default 0).")
    p_wait.add_argument("--timeout", type=float, default=DEFAULT_WAIT_TIMEOUT, help=f"Max seconds to wait (default {int(DEFAULT_WAIT_TIMEOUT)}).")
    p_wait.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL, help=f"Initial poll interval in seconds (default {DEFAULT_POLL_INTERVAL:g}).")
    p_wait.add_argument("--max-poll-interval", type=float, default=DEFAULT_MAX_POLL_INTERVAL, help=f"Steady-state max poll interval in seconds (default {DEFAULT_MAX_POLL_INTERVAL:g}).")
    p_wait.add_argument("--project", default=None, help="Project directory for config resolution (defaults to cwd).")
    p_wait.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_list = sub.add_parser("list", help="List interviews with project, title, ID, round, and state.")
    p_list.add_argument("--project", default=None, help="Filter by project name or path.")
    p_list.add_argument("--cwd", default=None, help="Working directory for config resolution (defaults to cwd).")
    p_list.add_argument("--include-finished", action="store_true", help="Include finished/archived interviews.")
    p_list.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_hist = sub.add_parser("history", help="Recover published questions, submitted decisions, notes, and edited diagrams.")
    p_hist.add_argument("interview", help="Interview UUID, legacy provider:session_id, or trusted board URL.")
    p_hist.add_argument("--include-html", action="store_true", help="Include full explanation_html in JSON output.")
    p_hist.add_argument("--no-download-images", action="store_true", help="Skip downloading reviewed diagram PNGs locally.")
    p_hist.add_argument("--project", default=None, help="Project directory for config resolution (defaults to cwd).")
    p_hist.add_argument("--json", action="store_true", help="Emit JSON output.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "start": cmd_start,
        "publish": cmd_publish,
        "wait": cmd_wait,
        "list": cmd_list,
        "history": cmd_history,
    }
    try:
        exit_code, payload, lines = handlers[args.command](args)
    except CliError as error:
        if getattr(args, "json", False):
            err_payload = {"ok": False, "code": error.code, "message": error.message}
            if error.details is not None:
                err_payload["details"] = error.details
            err_payload.update(error.extra)
            print(json.dumps(err_payload, ensure_ascii=True))
        print(f"Error [{error.code}]: {error.message}", file=sys.stderr)
        return error.exit_code
    except Exception as error:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "code": "unexpected_error", "message": str(error)}, ensure_ascii=True))
        print(f"Error [unexpected_error]: {error}", file=sys.stderr)
        return EXIT_ERROR

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=True))
    else:
        print("\n".join(lines))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
