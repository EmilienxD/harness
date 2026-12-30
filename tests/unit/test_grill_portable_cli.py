"""Focused subprocess & protocol suite for the portable five-command Grill CLI."""
from __future__ import annotations

import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid

import pytest


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "harness" / "planning" / "grill-me-in-cloud"
CLI_SCRIPT = PACKAGE / "scripts" / "grill.py"
PORTABLE_SKILL = PACKAGE / "SKILL.portable.md"

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
)
EDITED_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAEklEQVR4nGP4z8DwH4YZYAwAAAoPAf+rP9gLAAAAAElFTkSuQmCC"
)


def make_round(
    q1_html: str = "<p>Choose a transport.</p>",
    *,
    include_q2: bool = False,
    recommendation: str = "A",
) -> dict:
    questions = [
        {
            "id": "Q1",
            "question": "Which transport should Grill use?",
            "explanation_html": q1_html,
            "recommendation": recommendation,
            "options": [
                {"letter": "A", "label": "Portable CLI", "detail": "Explicit five-command CLI with durable submissions."},
                {"letter": "B", "label": "Provider hook", "detail": "Provider-specific hook and terminal relay."},
            ],
        }
    ]
    if include_q2:
        questions.append(
            {
                "id": "Q2",
                "question": "Should unanswered questions stay open?",
                "explanation_html": "<p>Omitted questions must not auto-accept recommendations.</p>",
                "recommendation": "A",
                "options": [
                    {"letter": "A", "label": "Keep open", "detail": "Carry unanswered questions into the next round."},
                    {"letter": "B", "label": "Auto-accept", "detail": "Treat omission as approval."},
                ],
            }
        )
    return {"questions": questions}


class MockPortableBoard:
    """In-memory loopback implementation of Agent 1's portable board API with fault injection."""

    def __init__(self, code: str = "2468"):
        self.code = code
        self.lock = threading.Lock()
        self.interviews: dict[str, dict] = {}
        self.rounds: dict[str, dict] = {}
        self.publications: dict[str, dict] = {}
        self.storage: dict[str, bytes] = {}
        self.assets: dict[str, dict] = {}
        self.requests: list[tuple[str, str, dict]] = []

        # Fault-injection hooks
        self.fail_upload_once_for: set[str] = set()
        self.drop_commit_response_once: bool = False
        self.status_503_remaining: int = 0
        self.fail_asset_download_remaining: int = 0
        self.redirect_all: bool = False

        board = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send_json(self, status: int, body: dict):
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _problem(self, status: int, code: str, message: str, details=None):
                err = {"code": code, "message": message}
                if details is not None:
                    err["details"] = details
                self._send_json(status, {"error": err})

            def _read_json(self):
                length = int(self.headers.get("Content-Length", "0"))
                if not length:
                    return {}
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _check_auth(self) -> bool:
                if board.redirect_all:
                    self.send_response(307)
                    self.send_header("Location", "http://evil.example/leak")
                    self.end_headers()
                    return False
                if self.headers.get("Authorization") != f"Bearer {board.code}":
                    self._problem(401, "unauthorized", "Access is required.")
                    return False
                return True

            def do_PUT(self):
                parsed = urllib.parse.urlsplit(self.path)
                if not parsed.path.startswith("/storage/"):
                    self._problem(404, "not_found", "Not found")
                    return
                object_path = urllib.parse.unquote(parsed.path[len("/storage/") :])
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                with board.lock:
                    board.requests.append(("PUT", parsed.path, dict(self.headers)))
                    for ref in list(board.fail_upload_once_for):
                        if object_path.endswith(ref) or ref in object_path:
                            board.fail_upload_once_for.remove(ref)
                            self._send_json(503, {"code": "TransientStorageError"})
                            return
                    if object_path in board.storage:
                        self._send_json(409, {"statusCode": "409", "error": "Duplicate"})
                        return
                    board.storage[object_path] = data
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                with board.lock:
                    board.requests.append(("GET", self.path, dict(self.headers)))
                if not self._check_auth():
                    return
                path = parsed.path
                query = urllib.parse.parse_qs(parsed.query)

                if path == "/api/v1/interviews":
                    proj_filter = (query.get("project") or [""])[0].strip()
                    include_finished = (query.get("include_finished") or ["true"])[0] != "false"
                    with board.lock:
                        items = []
                        for iv in board.interviews.values():
                            if not include_finished and iv["finished_at"]:
                                continue
                            if proj_filter:
                                match = (
                                    iv["project_path"] == proj_filter
                                    or (iv["project_name"] or "").lower() == proj_filter.lower()
                                )
                                if not match:
                                    continue
                            items.append(board._summary(iv))
                    self._send_json(200, {"interviews": items})
                    return

                if path.startswith("/api/v1/interviews/") and path.endswith("/history"):
                    ref = urllib.parse.unquote(path[len("/api/v1/interviews/") : -len("/history")])
                    include_html = (query.get("include_html") or ["false"])[0] == "true"
                    with board.lock:
                        iv = board._find_interview(ref)
                        if not iv:
                            self._problem(404, "interview_not_found", "Interview not found.")
                            return
                        rounds_out = []
                        for r in sorted(iv["rounds"], key=lambda x: x["number"]):
                            subs = [board._enrich_submission(s, r["payload"]) for s in r["submissions"]]
                            rounds_out.append(
                                {
                                    "id": r["id"],
                                    "number": r["number"],
                                    "status": r["status"],
                                    "created_at": r["created_at"],
                                    "questions": [
                                        {
                                            "id": q["id"],
                                            "question": q["question"],
                                            "recommendation": q["recommendation"],
                                            "options": q["options"],
                                            **({"explanation_html": q["explanation_html"]} if include_html else {}),
                                        }
                                        for q in r["payload"]["questions"]
                                    ],
                                    "latest_submission_version": r["latest_submission_version"],
                                    "latest_submission": subs[-1] if subs else None,
                                    "submissions": subs,
                                }
                            )
                        self._send_json(200, {"interview": board._summary(iv), "rounds": rounds_out})
                    return

                if path.startswith("/api/v1/interviews/"):
                    ref = urllib.parse.unquote(path[len("/api/v1/interviews/") :])
                    with board.lock:
                        iv = board._find_interview(ref)
                        if not iv:
                            self._problem(404, "interview_not_found", "Interview not found.")
                            return
                        self._send_json(
                            200,
                            {
                                "interview": board._summary(iv),
                                "rounds": [
                                    {"id": r["id"], "number": r["number"], "status": r["status"]}
                                    for r in iv["rounds"]
                                ],
                            },
                        )
                    return

                if path.startswith("/api/v1/rounds/") and path.endswith("/status"):
                    round_id = path[len("/api/v1/rounds/") : -len("/status")]
                    with board.lock:
                        if board.status_503_remaining > 0:
                            board.status_503_remaining -= 1
                            self._problem(503, "temporarily_unavailable", "Temporary board outage.")
                            return
                        r = board.rounds.get(round_id)
                        if not r:
                            self._problem(404, "round_not_found", "Round not found.")
                            return
                        iv = board.interviews[r["interview_id"]]
                        active = next((x for x in iv["rounds"] if x["status"] == "active"), None)
                        ver = r["latest_submission_version"]
                        state = (
                            "finished"
                            if iv["finished_at"]
                            else "superseded"
                            if r["status"] == "superseded"
                            else "submitted"
                            if ver > 0
                            else "pending"
                        )
                        self._send_json(
                            200,
                            {
                                "interview_id": iv["id"],
                                "round_id": r["id"],
                                "round_number": r["number"],
                                "round_status": r["status"],
                                "finished": bool(iv["finished_at"]),
                                "finished_at": iv["finished_at"],
                                "state": state,
                                "submission_id": r["submissions"][-1]["id"] if r["submissions"] else None,
                                "submission_version": ver,
                                "submitted_at": r["submissions"][-1]["created_at"] if r["submissions"] else None,
                                "active_round_id": active["id"] if active else None,
                                "active_round_number": active["number"] if active else None,
                            },
                        )
                    return

                if path.startswith("/api/v1/rounds/") and "/submissions/" in path:
                    rest = path[len("/api/v1/rounds/") :]
                    round_id, ver_or_id = rest.split("/submissions/", 1)
                    with board.lock:
                        r = board.rounds.get(round_id)
                        if not r:
                            self._problem(404, "round_not_found", "Round not found.")
                            return
                        sub = None
                        if ver_or_id == "latest" and r["submissions"]:
                            sub = r["submissions"][-1]
                        elif ver_or_id.isdigit():
                            sub = next((s for s in r["submissions"] if s["version"] == int(ver_or_id)), None)
                        else:
                            sub = next((s for s in r["submissions"] if s["id"] == ver_or_id), None)
                        if not sub:
                            self._problem(404, "submission_not_found", "Submission not found.")
                            return
                        self._send_json(
                            200,
                            {
                                "interview_id": r["interview_id"],
                                "round_id": r["id"],
                                "round_number": r["number"],
                                "round_status": r["status"],
                                "submission": board._enrich_submission(sub, r["payload"]),
                            },
                        )
                    return

                if path.startswith("/api/v1/assets/"):
                    asset_id = path[len("/api/v1/assets/") :]
                    with board.lock:
                        if board.fail_asset_download_remaining > 0:
                            board.fail_asset_download_remaining -= 1
                            self._problem(500, "asset_unavailable", "Temporary asset error.")
                            return
                        asset = board.assets.get(asset_id)
                        if not asset:
                            self._problem(404, "asset_not_found", "Asset not found.")
                            return
                        data = asset["bytes"]
                        etag = asset["sha256"]
                        media_type = asset["media_type"]
                    self.send_response(200)
                    self.send_header("Content-Type", media_type)
                    self.send_header("ETag", f'"{etag}"')
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

                if path.startswith("/api/v1/publications/"):
                    pub_id = path[len("/api/v1/publications/") :]
                    with board.lock:
                        pub = board.publications.get(pub_id)
                        if not pub:
                            self._problem(404, "publication_not_found", "Publication not found.")
                            return
                        self._send_json(
                            200,
                            {
                                "publication": {
                                    "id": pub["id"],
                                    "status": pub["status"],
                                    "interview_id": pub["interview_id"],
                                    "committed_round_id": pub.get("committed_round_id"),
                                }
                            },
                        )
                    return

                self._problem(404, "not_found", "Endpoint not found.")

            def do_POST(self):
                parsed = urllib.parse.urlsplit(self.path)
                with board.lock:
                    board.requests.append(("POST", self.path, dict(self.headers)))
                if not self._check_auth():
                    return
                path = parsed.path
                body = self._read_json()

                if path == "/api/v1/interviews":
                    with board.lock:
                        iv_id = str(uuid.uuid4())
                        proj = body.get("project") or {}
                        iv = {
                            "id": iv_id,
                            "title": body.get("title") or "",
                            "provider": body.get("provider"),
                            "project_name": proj.get("name"),
                            "project_path": proj.get("path"),
                            "finished_at": None,
                            "rounds": [],
                        }
                        board.interviews[iv_id] = iv
                        summary = board._summary(iv)
                    self._send_json(201, {"interview": summary, "url": summary["url"]})
                    return

                if path.startswith("/api/v1/interviews/") and path.endswith("/publications/prepare"):
                    ref = urllib.parse.unquote(path[len("/api/v1/interviews/") : -len("/publications/prepare")])
                    key = (self.headers.get("Idempotency-Key") or "").strip()
                    if not key:
                        self._problem(400, "missing_idempotency_key", "Idempotency-Key required")
                        return
                    with board.lock:
                        iv = board._find_interview(ref)
                        if not iv:
                            self._problem(404, "interview_not_found", "Interview not found.")
                            return
                        fp = hashlib.sha256(
                            json.dumps({"interview_id": iv["id"], **body}, sort_keys=True).encode("utf-8")
                        ).hexdigest()
                        existing = next(
                            (
                                p
                                for p in board.publications.values()
                                if p["interview_id"] == iv["id"] and p["idempotency_key"] == key
                            ),
                            None,
                        )
                        if existing:
                            if existing["fingerprint"] != fp:
                                self._problem(409, "idempotency_conflict", "Different content for same key.")
                                return
                            pub = existing
                        else:
                            pub_id = str(uuid.uuid4())
                            manifest = []
                            for idx, asset in enumerate(body.get("assets") or []):
                                aid = str(uuid.uuid4())
                                obj = f"{iv['id']}/{pub_id}/{idx}/{asset['reference']}"
                                manifest.append({**asset, "id": aid, "object_path": obj})
                            pub = {
                                "id": pub_id,
                                "interview_id": iv["id"],
                                "idempotency_key": key,
                                "fingerprint": fp,
                                "body": body,
                                "manifest": manifest,
                                "status": "uploading" if manifest else "prepared",
                                "committed_round_id": None,
                            }
                            board.publications[pub_id] = pub
                        targets = []
                        if pub["status"] != "committed":
                            for item in pub["manifest"]:
                                if item["object_path"] not in board.storage:
                                    targets.append(
                                        {
                                            "reference": item["reference"],
                                            "path": item["object_path"],
                                            "token": "tok",
                                            "signed_url": f"{board.url}/storage/{urllib.parse.quote(item['object_path'], safe='/')}",
                                        }
                                    )
                        self._send_json(
                            200,
                            {
                                "publication": {
                                    "id": pub["id"],
                                    "interview_id": pub["interview_id"],
                                    "status": pub["status"],
                                },
                                "upload_targets": targets,
                            },
                        )
                    return

                if path.startswith("/api/v1/publications/") and path.endswith("/commit"):
                    pub_id = path[len("/api/v1/publications/") : -len("/commit")]
                    key = (self.headers.get("Idempotency-Key") or "").strip()
                    with board.lock:
                        pub = board.publications.get(pub_id)
                        if not pub:
                            self._problem(404, "publication_not_found", "Publication not found.")
                            return
                        if pub["idempotency_key"] != key:
                            self._problem(409, "idempotency_conflict", "Mismatched key.")
                            return
                        iv = board.interviews[pub["interview_id"]]
                        if pub["status"] == "committed":
                            r = board.rounds[pub["committed_round_id"]]
                            self._send_json(
                                200,
                                {
                                    "interview_id": iv["id"],
                                    "round_id": r["id"],
                                    "round_number": r["number"],
                                    "provider": iv["provider"],
                                    "url": f"{board.url}/?interview={iv['id']}",
                                },
                            )
                            return

                        for item in pub["manifest"]:
                            raw = board.storage.get(item["object_path"])
                            if raw is None:
                                self._problem(422, "missing_asset", f"Missing {item['reference']}")
                                return
                            if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                                self._problem(422, "asset_hash_mismatch", f"Hash mismatch {item['reference']}")
                                return

                        expected_round_id = pub["body"].get("expected_round_id")
                        expected_version = pub["body"].get("expected_submission_version")
                        active = next((x for x in iv["rounds"] if x["status"] == "active"), None)
                        if expected_round_id is None:
                            if iv["rounds"]:
                                self._problem(
                                    409,
                                    "stale_predecessor",
                                    "Already has rounds.",
                                    {
                                        "active_round_id": active["id"] if active else None,
                                        "active_round_number": active["number"] if active else None,
                                        "latest_submission_version": active["latest_submission_version"] if active else 0,
                                    },
                                )
                                return
                        else:
                            if not active or active["id"] != expected_round_id:
                                self._problem(
                                    409,
                                    "stale_predecessor",
                                    "Interview already advanced.",
                                    {
                                        "active_round_id": active["id"] if active else None,
                                        "active_round_number": active["number"] if active else None,
                                        "latest_submission_version": active["latest_submission_version"] if active else 0,
                                    },
                                )
                                return
                            if active["latest_submission_version"] != expected_version:
                                self._problem(
                                    409,
                                    "stale_submission_version",
                                    "Newer answers submitted.",
                                    {
                                        "active_round_id": active["id"],
                                        "active_round_number": active["number"],
                                        "latest_submission_version": active["latest_submission_version"],
                                    },
                                )
                                return

                        if active:
                            active["status"] = "superseded"
                        if pub["body"].get("title"):
                            iv["title"] = pub["body"]["title"]
                        if pub["body"].get("provider"):
                            iv["provider"] = pub["body"]["provider"]
                        new_num = len(iv["rounds"]) + 1
                        new_round_id = str(uuid.uuid4())
                        r = {
                            "id": new_round_id,
                            "interview_id": iv["id"],
                            "number": new_num,
                            "status": "active",
                            "payload": pub["body"]["payload"],
                            "created_at": "2026-12-30T00:00:00Z",
                            "latest_submission_version": 0,
                            "submissions": [],
                        }
                        iv["rounds"].append(r)
                        board.rounds[new_round_id] = r
                        pub["status"] = "committed"
                        pub["committed_round_id"] = new_round_id

                        if board.drop_commit_response_once:
                            board.drop_commit_response_once = False
                            self._problem(503, "simulated_lost_response", "Connection lost after commit.")
                            return

                        self._send_json(
                            200,
                            {
                                "interview_id": iv["id"],
                                "round_id": r["id"],
                                "round_number": r["number"],
                                "provider": iv["provider"],
                                "url": f"{board.url}/?interview={iv['id']}",
                            },
                        )
                    return

                self._problem(404, "not_found", "Endpoint not found.")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def _find_interview(self, ref: str) -> dict | None:
        return self.interviews.get(ref.lower())

    def _summary(self, iv: dict) -> dict:
        active = next((x for x in iv["rounds"] if x["status"] == "active"), None)
        ver = active["latest_submission_version"] if active else 0
        state = (
            "finished"
            if iv["finished_at"]
            else "empty"
            if not active
            else "submitted"
            if ver > 0
            else "awaiting_answers"
        )
        return {
            "id": iv["id"],
            "title": iv["title"],
            "provider": iv["provider"],
            "project_name": iv["project_name"],
            "project_path": iv["project_path"],
            "state": state,
            "active_round_id": active["id"] if active else None,
            "active_round_number": active["number"] if active else None,
            "latest_submission_version": ver,
            "url": f"{self.url}/?interview={iv['id']}",
        }

    def _enrich_submission(self, sub: dict, payload: dict) -> dict:
        by_id = {q["id"]: q for q in payload["questions"]}
        answered = {a["question_id"] for a in sub["answers"]}
        enriched_answers = []
        for a in sub["answers"]:
            q = by_id.get(a["question_id"], {})
            opt = next((o for o in q.get("options", []) if o["letter"] == a.get("selected_option")), None)
            enriched_answers.append(
                {
                    "question_id": a["question_id"],
                    "question": q.get("question"),
                    "recommendation": q.get("recommendation"),
                    "selected_option": a.get("selected_option"),
                    "selected_label": opt["label"] if opt else a.get("selected_label"),
                    "selected_detail": opt["detail"] if opt else None,
                    "note": a.get("note"),
                    "options": q.get("options", []),
                    "diagram_feedback": [
                        {**d, "url": f"/api/v1/assets/{d['asset_id']}"} for d in a.get("diagram_feedback", [])
                    ],
                }
            )
        return {
            "id": sub["id"],
            "round_id": sub["round_id"],
            "version": sub["version"],
            "prompt": sub["prompt"],
            "answers": enriched_answers,
            "unanswered_question_ids": [q["id"] for q in payload["questions"] if q["id"] not in answered],
            "notes": sub.get("notes"),
            "diagram_revisions": sub.get("diagram_revisions", {}),
            "images": [{**img, "url": f"/api/v1/assets/{img['asset_id']}"} for img in sub.get("images", [])],
            "source": "board",
            "created_at": sub["created_at"],
        }

    def submit_round(
        self,
        round_id: str,
        answers: list[dict],
        *,
        notes: str | None = None,
        edited_png: bytes | None = None,
        diagram_id: str = "flow",
    ) -> dict:
        with self.lock:
            r = self.rounds[round_id]
            ver = r["latest_submission_version"] + 1
            images = []
            answers_copy = json.loads(json.dumps(answers))
            if edited_png is not None:
                aid = str(uuid.uuid4())
                sha = hashlib.sha256(edited_png).hexdigest()
                self.assets[aid] = {"bytes": edited_png, "sha256": sha, "media_type": "image/png"}
                img_meta = {
                    "asset_id": aid,
                    "question_id": answers_copy[0]["question_id"],
                    "diagram_id": diagram_id,
                    "scene_revision": f"rev-{ver}",
                    "sha256": sha,
                    "byte_size": len(edited_png),
                    "media_type": "image/png",
                    "summary": "Moved node right",
                }
                images.append(img_meta)
                answers_copy[0].setdefault("diagram_feedback", []).append(
                    {
                        "diagram_id": diagram_id,
                        "summary": "Moved node right",
                        "scene_revision": f"rev-{ver}",
                        "asset_id": aid,
                    }
                )
            sub = {
                "id": str(uuid.uuid4()),
                "round_id": round_id,
                "version": ver,
                "prompt": f"Submitted v{ver}",
                "answers": answers_copy,
                "notes": notes,
                "diagram_revisions": {f"Q1/{diagram_id}": f"rev-{ver}"} if edited_png else {},
                "images": images,
                "created_at": "2026-12-30T00:01:00Z",
            }
            r["submissions"].append(sub)
            r["latest_submission_version"] = ver
            return sub

    def finish_interview(self, interview_id: str):
        with self.lock:
            self.interviews[interview_id]["finished_at"] = "2026-12-30T00:05:00Z"


@pytest.fixture
def board():
    server = MockPortableBoard()
    yield server
    server.close()


def make_env(tmp_path: Path, board_url: str | None = None, code: str | None = None, state_dir: Path | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in {"HARNESS_GRILL_URL", "HARNESS_GRILL_CODE", "HARNESS_STATE_DIR", "HARNESS_GRILL_PROVIDER"}}
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["HARNESS_STATE_DIR"] = str(state_dir or (tmp_path / "state"))
    if board_url is not None:
        env["HARNESS_GRILL_URL"] = board_url
    if code is not None:
        env["HARNESS_GRILL_CODE"] = code
    return env


def run_cli(
    args: list[str],
    *,
    cwd: Path,
    env: dict,
    script: Path = CLI_SCRIPT,
    timeout: float = 15.0,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def stage_portable_skill(dest_root: Path) -> Path:
    """Reproducible staging recipe for the exact portable skill payload."""
    skill_dir = dest_root / "grill-me-in-cloud"
    (skill_dir / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(PORTABLE_SKILL, skill_dir / "SKILL.md")
    shutil.copy2(CLI_SCRIPT, skill_dir / "scripts" / "grill.py")
    return skill_dir


def test_staging_and_windows_paths_with_spaces_from_unrelated_cwd(tmp_path, board):
    staged = stage_portable_skill(tmp_path / "My Staged Skills")
    assert sorted(p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()) == [
        "SKILL.md",
        "scripts/grill.py",
    ]
    assert "disable-model-invocation: true" in (staged / "SKILL.md").read_text(encoding="utf-8")

    unrelated_cwd = tmp_path / "Unrelated Working Dir"
    project_dir = tmp_path / "Project With Spaces"
    state_dir = tmp_path / "Private State Dir"
    unrelated_cwd.mkdir()
    project_dir.mkdir()
    env = make_env(tmp_path, board.url, board.code, state_dir=state_dir)

    res = run_cli(
        ["start", "--title", "Space Path Interview", "--project", str(project_dir), "--provider", "antigravity", "--json"],
        cwd=unrelated_cwd,
        env=env,
        script=staged / "scripts" / "grill.py",
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["project"]["name"] == "Project With Spaces"
    assert not Path(data["round_json"]).resolve().is_relative_to(project_dir.resolve())
    assert Path(data["assets_dir"]).is_dir()


def test_config_precedence_secrets_hygiene_foreign_url_and_redirect_rejection(tmp_path, board):
    project = tmp_path / "proj"
    project.mkdir()
    state = tmp_path / "state"
    (project / ".harness").mkdir()
    # Committed config supplies URL, NEVER code.
    (project / ".harness" / "config.json").write_text(
        json.dumps({"version": 1, "grill": {"url": board.url, "code": "0000"}}),
        encoding="utf-8",
    )
    (project / ".harness" / "config.local.json").write_text(
        json.dumps({"version": 1, "grill": {"code": board.code}}),
        encoding="utf-8-sig",
    )
    env = make_env(tmp_path, board_url="http://127.0.0.1:1", code="9999", state_dir=state)

    started = run_cli(["start", "--title", "Config Precedence", "--json"], cwd=project, env=env)
    assert started.returncode == 0, started.stderr
    assert board.code not in started.stdout + started.stderr
    iv = json.loads(started.stdout)
    state_text = (state / "grill" / "interviews" / iv["interview_id"] / "state.json").read_text(encoding="utf-8")
    assert board.code not in state_text

    # Foreign URL must be rejected BEFORE any request hits the foreign host.
    foreign_hits: list[str] = []

    class ForeignHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            foreign_hits.append(self.headers.get("Authorization") or "")
            self.send_response(200)
            self.end_headers()

    foreign = ThreadingHTTPServer(("127.0.0.1", 0), ForeignHandler)
    t = threading.Thread(target=foreign.serve_forever, daemon=True)
    t.start()
    try:
        foreign_url = f"http://127.0.0.1:{foreign.server_port}/?interview={iv['interview_id']}"
        for cmd in (["wait", foreign_url, "--json"], ["history", foreign_url, "--json"], ["publish", foreign_url, "--json"]):
            res = run_cli(cmd, cwd=project, env=env)
            assert res.returncode == 1
            assert json.loads(res.stdout)["code"] == "foreign_url"
            assert board.code not in res.stdout + res.stderr
        assert foreign_hits == []
    finally:
        foreign.shutdown()
        foreign.server_close()
        t.join()

    # HTTP redirect on trusted origin must be blocked so credentials never leak.
    board.redirect_all = True
    try:
        redir = run_cli(["list", "--json"], cwd=project, env=env)
        assert redir.returncode != 0
        assert json.loads(redir.stdout)["code"] == "redirect_blocked"
        assert board.code not in redir.stdout + redir.stderr
    finally:
        board.redirect_all = False


def test_two_interviews_in_one_project_writes_do_not_publish_validation_fix_in_place_and_media(tmp_path, board):
    unrelated_cwd = tmp_path / "elsewhere"
    project = tmp_path / "shared-project"
    unrelated_cwd.mkdir()
    project.mkdir()
    env = make_env(tmp_path, board.url, board.code)

    iv1 = json.loads(
        run_cli(["start", "--title", "First Interview", "--project", str(project), "--json"], cwd=unrelated_cwd, env=env).stdout
    )
    iv2 = json.loads(
        run_cli(["start", "--title", "Second Interview", "--project", str(project), "--json"], cwd=unrelated_cwd, env=env).stdout
    )
    assert iv1["interview_id"] != iv2["interview_id"]
    assert iv1["round_json"] != iv2["round_json"]
    assert iv1["assets_dir"] != iv2["assets_dir"]

    # Write invalid round.json + valid PNG: writing alone publishes NOTHING.
    (Path(iv1["assets_dir"]) / "shot.png").write_bytes(TINY_PNG)
    bad_round = make_round('<p>See shot</p><img src="assets/shot.png" alt="Shot">', recommendation="D")
    Path(iv1["round_json"]).write_text(json.dumps(bad_round), encoding="utf-8")

    listed = json.loads(run_cli(["list", "--project", "shared-project", "--json"], cwd=unrelated_cwd, env=env).stdout)
    assert {item["id"]: item["state"] for item in listed["interviews"]} == {
        iv1["interview_id"]: "empty",
        iv2["interview_id"]: "empty",
    }

    # Explicit publish catches validation error pointing to exact round.json without hitting the board.
    req_count_before = len(board.requests)
    bad_pub = run_cli(["publish", iv1["interview_id"], "--project", str(project), "--json"], cwd=unrelated_cwd, env=env)
    assert bad_pub.returncode == 1
    assert json.loads(bad_pub.stdout)["code"] == "validation_error"
    assert iv1["round_json"] in bad_pub.stderr
    assert len(board.requests) == req_count_before

    # Fix the SAME round.json in place, optionally include a real generated MP4 video when ffmpeg is installed.
    html = (
        '<p>Media + Mermaid</p><img src="assets/shot.png" alt="Shot">'
        '<figure data-grill-diagram="flow"><pre class="mermaid">flowchart LR\n A --&gt; B</pre>'
        "<figcaption>Flow</figcaption></figure>"
    )
    if shutil.which("ffmpeg"):
        clip = Path(iv1["assets_dir"]) / "demo.mp4"
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=5:d=0.4",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.4",
                "-c:v", "libx264", "-c:a", "aac", str(clip),
            ],
            check=True,
            capture_output=True,
            timeout=15,
        )
        html += '<video src="assets/demo.mp4" controls></video>'

    Path(iv1["round_json"]).write_text(json.dumps(make_round(html)), encoding="utf-8")
    pub1 = run_cli(["publish", iv1["interview_id"], "--project", str(project), "--json"], cwd=unrelated_cwd, env=env)
    assert pub1.returncode == 0, pub1.stderr
    pub1_data = json.loads(pub1.stdout)
    assert pub1_data["round_number"] == 1
    assert pub1_data["summary"].startswith("Round 1 with 1 questions available at ")

    # Interview 2 stays completely unaffected and isolated.
    Path(iv2["round_json"]).write_text(json.dumps(make_round("<p>Interview 2 only.</p>")), encoding="utf-8")
    pub2 = run_cli(["publish", iv2["interview_id"], "--project", str(project), "--json"], cwd=unrelated_cwd, env=env)
    assert pub2.returncode == 0, pub2.stderr
    assert len(board.interviews[iv1["interview_id"]]["rounds"]) == 1
    assert len(board.interviews[iv2["interview_id"]]["rounds"]) == 1


def test_interrupted_upload_and_lost_commit_response_retry_without_duplicate_rounds(tmp_path, board):
    project = tmp_path / "proj"
    project.mkdir()
    env = make_env(tmp_path, board.url, board.code)

    iv = json.loads(run_cli(["start", "--title", "Retry Test", "--json"], cwd=project, env=env).stdout)
    assets = Path(iv["assets_dir"])
    (assets / "one.png").write_bytes(TINY_PNG)
    (assets / "two.png").write_bytes(EDITED_PNG)
    Path(iv["round_json"]).write_text(
        json.dumps(make_round('<img src="assets/one.png" alt="1"><img src="assets/two.png" alt="2">')),
        encoding="utf-8",
    )

    # Attempt 1: upload of two.png fails transiently.
    board.fail_upload_once_for.add("assets/two.png")
    attempt1 = run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env)
    assert attempt1.returncode == 1
    assert json.loads(attempt1.stdout)["code"] == "upload_failed"
    assert len(board.interviews[iv["interview_id"]]["rounds"]) == 0

    # Attempt 2: retry skips already-uploaded one.png, uploads two.png, server commits, response is LOST!
    board.drop_commit_response_once = True
    attempt2 = run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env)
    assert attempt2.returncode == 1
    assert json.loads(attempt2.stdout)["code"] == "simulated_lost_response"
    assert len(board.interviews[iv["interview_id"]]["rounds"]) == 1
    committed_round_id = board.interviews[iv["interview_id"]]["rounds"][0]["id"]

    # Attempt 3: retry with exact same Idempotency-Key recovers the ALREADY committed Round 1 without duplicating!
    attempt3 = run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env)
    assert attempt3.returncode == 0, attempt3.stderr
    data3 = json.loads(attempt3.stdout)
    assert data3["round_id"] == committed_round_id
    assert data3["round_number"] == 1
    assert len(board.interviews[iv["interview_id"]]["rounds"]) == 1

    # Verify all prepare calls shared the exact same Idempotency-Key.
    prepare_keys = [
        hdrs.get("Idempotency-Key")
        for method, path, hdrs in board.requests
        if method == "POST" and path.endswith("/publications/prepare")
    ]
    assert len(prepare_keys) == 3
    assert len(set(prepare_keys)) == 1


def test_corrected_submission_cannot_be_skipped_even_when_sibling_reads_v2(tmp_path, board):
    project = tmp_path / "proj"
    project.mkdir()
    env = make_env(tmp_path, board.url, board.code)

    iv = json.loads(run_cli(["start", "--title", "Concurrency Test", "--json"], cwd=project, env=env).stdout)
    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 1</p>")), encoding="utf-8")
    r1 = json.loads(run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env).stdout)

    # Developer submits v1; agent reads v1.
    board.submit_round(r1["round_id"], [{"question_id": "Q1", "selected_option": "A", "note": "v1"}])
    w1 = json.loads(run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=env).stdout)
    assert w1["submission_version"] == 1

    # Case A: Developer submits v2 and ANOTHER local process reads v2 (updating shared state.json to v2).
    # Publisher A explicitly bound to (R1, v1) MUST be rejected with exit 15 (stale_submission_version).
    board.submit_round(r1["round_id"], [{"question_id": "Q1", "selected_option": "B", "note": "corrected v2"}])
    w2 = json.loads(run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=env).stdout)
    assert w2["submission_version"] == 2

    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 2 based on v1</p>")), encoding="utf-8")
    stale_explicit = run_cli(
        ["publish", iv["interview_id"], "--after-round", r1["round_id"], "--after-version", "1", "--json"],
        cwd=project,
        env=env,
    )
    assert stale_explicit.returncode == 15
    assert json.loads(stale_explicit.stdout)["code"] == "stale_submission_version"
    assert len(board.interviews[iv["interview_id"]]["rounds"]) == 1

    # Case B: Interrupted publish bound to v2 fails upload -> v3 submitted -> sibling reads v3 -> retry WITHOUT flags
    # MUST still reuse persisted v2 precondition and get rejected (exit 15), never silently skipping v3!
    (Path(iv["assets_dir"]) / "pic.png").write_bytes(TINY_PNG)
    Path(iv["round_json"]).write_text(
        json.dumps(make_round('<p>Round 2 based on v2</p><img src="assets/pic.png" alt="pic">')),
        encoding="utf-8",
    )
    board.fail_upload_once_for.add("assets/pic.png")
    failed = run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env)
    assert failed.returncode == 1

    board.submit_round(r1["round_id"], [{"question_id": "Q1", "selected_option": "A", "note": "final v3"}])
    w3 = json.loads(run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=env).stdout)
    assert w3["submission_version"] == 3

    stale_retry = run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env)
    assert stale_retry.returncode == 15
    assert json.loads(stale_retry.stdout)["code"] == "stale_submission_version"
    assert len(board.interviews[iv["interview_id"]]["rounds"]) == 1

    # Reconsidered publication against v3 succeeds as Round 2.
    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 2 based on v3</p>")), encoding="utf-8")
    r2 = run_cli(
        ["publish", iv["interview_id"], "--after-round", r1["round_id"], "--after-version", "3", "--json"],
        cwd=project,
        env=env,
    )
    assert r2.returncode == 0, r2.stderr
    assert json.loads(r2.stdout)["round_number"] == 2

    # Publishing again against superseded Round 1 returns stale_predecessor (exit 15).
    stale_pred = run_cli(
        ["publish", iv["interview_id"], "--after-round", r1["round_id"], "--after-version", "3", "--json"],
        cwd=project,
        env=env,
    )
    assert stale_pred.returncode == 15
    assert json.loads(stale_pred.stdout)["code"] == "stale_predecessor"


def test_wait_pending_quiet_transient_outage_timeout_cancel_terminal_states_and_download_retry(tmp_path, board):
    project = tmp_path / "proj"
    project.mkdir()
    env = make_env(tmp_path, board.url, board.code)

    iv = json.loads(run_cli(["start", "--title", "Wait States", "--json"], cwd=project, env=env).stdout)
    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 1</p>", include_q2=True)), encoding="utf-8")
    r1 = json.loads(run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env).stdout)

    # 1. Pending timeout: quiet output while polling ONLY /status, exits 10.
    req_start = len(board.requests)
    timed_out = run_cli(
        ["wait", iv["interview_id"], "--round", r1["round_id"], "--timeout", "0.35", "--poll-interval", "0.1", "--max-poll-interval", "0.1"],
        cwd=project,
        env=env,
    )
    assert timed_out.returncode == 10
    assert timed_out.stdout == ""
    assert "Timed out" in timed_out.stderr
    polled_paths = [path for method, path, _ in board.requests[req_start:] if method == "GET"]
    assert polled_paths and all(p == f"/api/v1/rounds/{r1['round_id']}/status" for p in polled_paths)

    # 2. Prompt cancellation (SIGINT / CTRL_BREAK_EVENT) exits 130 without mutating the board.
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {}
    proc = subprocess.Popen(
        [
            sys.executable, str(CLI_SCRIPT),
            "wait", iv["interview_id"], "--round", r1["round_id"],
            "--timeout", "30", "--poll-interval", "0.2", "--max-poll-interval", "0.5",
        ],
        cwd=project,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )
    time.sleep(0.4)
    t0 = time.monotonic()
    if os.name == "nt":
        proc.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        proc.send_signal(signal.SIGINT)
    out, err = proc.communicate(timeout=5)
    elapsed = time.monotonic() - t0
    assert proc.returncode == 130, (proc.returncode, out, err)
    assert elapsed < 2.5
    assert out == ""
    assert "Interrupted" in err

    # 3. Invalid credentials -> exit 14, no secret leaked.
    bad_env = make_env(tmp_path, board.url, "0000")
    unauth = run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=bad_env)
    assert unauth.returncode == 14
    assert "0000" not in unauth.stdout + unauth.stderr

    # 4. Missing round / interview -> exit 13.
    missing = run_cli(["wait", iv["interview_id"], "--round", str(uuid.uuid4()), "--json"], cwd=project, env=env)
    assert missing.returncode == 13
    missing_iv = run_cli(["history", str(uuid.uuid4()), "--json"], cwd=project, env=env)
    assert missing_iv.returncode == 13

    # 5. Transient 503 outage during wait heals internally; recoverable image download failure exits 16 then retry succeeds!
    board.status_503_remaining = 2
    board.fail_asset_download_remaining = 3  # Exhausts all 3 internal download attempts so CLI surfaces exit 16!

    def submit_soon():
        time.sleep(0.3)
        board.submit_round(
            r1["round_id"],
            [{"question_id": "Q1", "selected_option": "A", "note": "With diagram"}],
            notes="Keep Q2 open",
            edited_png=EDITED_PNG,
        )

    submitter = threading.Thread(target=submit_soon, daemon=True)
    submitter.start()
    dl_fail = run_cli(
        ["wait", iv["interview_id"], "--round", r1["round_id"], "--timeout", "10", "--poll-interval", "0.1", "--max-poll-interval", "0.2", "--json"],
        cwd=project,
        env=env,
    )
    submitter.join()
    assert dl_fail.returncode == 16
    dl_fail_data = json.loads(dl_fail.stdout)
    assert dl_fail_data["state"] == "download_error"
    assert len(dl_fail_data["download_failures"]) == 1

    # 6. Retry wait (non-destructive, repeatable read!): now asset download succeeds, and repeat wait returns immediately!
    read1 = run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=env)
    assert read1.returncode == 0, read1.stderr
    data1 = json.loads(read1.stdout)
    assert data1["submission_version"] == 1
    assert data1["submission"]["unanswered_question_ids"] == ["Q2"]
    assert data1["submission"]["notes"] == "Keep Q2 open"
    local_img = Path(data1["downloaded_images"][0]["local_path"])
    assert local_img.read_bytes() == EDITED_PNG

    read2 = run_cli(["wait", iv["url"], "--round", r1["round_id"], "--json"], cwd=project, env=env)
    assert read2.returncode == 0, read2.stderr
    assert json.loads(read2.stdout)["submission"]["id"] == data1["submission"]["id"]

    # 7. Superseded round -> exit 11 reporting active round.
    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 2</p>")), encoding="utf-8")
    r2 = json.loads(
        run_cli(
            ["publish", iv["interview_id"], "--after-round", r1["round_id"], "--after-version", "1", "--json"],
            cwd=project,
            env=env,
        ).stdout
    )
    superseded = run_cli(["wait", iv["interview_id"], "--round", r1["round_id"], "--json"], cwd=project, env=env)
    assert superseded.returncode == 11
    sup_data = json.loads(superseded.stdout)
    assert sup_data["code"] == "superseded"
    assert sup_data["active_round_id"] == r2["round_id"]
    assert sup_data["active_round_number"] == 2

    # 8. Finished interview -> exit 12.
    board.finish_interview(iv["interview_id"])
    finished = run_cli(["wait", iv["interview_id"], "--round", r2["round_id"], "--json"], cwd=project, env=env)
    assert finished.returncode == 12
    assert json.loads(finished.stdout)["code"] == "finished"


def test_fresh_machine_recovery_by_url_and_id_without_local_state_or_transcript(tmp_path, board):
    project = tmp_path / "proj"
    project.mkdir()
    state_a = tmp_path / "machine-a-state"
    env_a = make_env(tmp_path, board.url, board.code, state_dir=state_a)

    iv = json.loads(
        run_cli(["start", "--title", "Overnight Recovery", "--provider", "antigravity", "--json"], cwd=project, env=env_a).stdout
    )
    Path(iv["round_json"]).write_text(json.dumps(make_round("<p>Round 1 context</p>", include_q2=True)), encoding="utf-8")
    r1 = json.loads(run_cli(["publish", iv["interview_id"], "--json"], cwd=project, env=env_a).stdout)

    # Developer submits while local machine is offline; then wipe machine A local state completely!
    board.submit_round(
        r1["round_id"],
        [{"question_id": "Q1", "selected_option": "A", "note": "Go with portable CLI"}],
        notes="Resume tomorrow on another provider",
        edited_png=EDITED_PNG,
    )
    shutil.rmtree(state_a)

    # Fresh machine B with empty disposable state and zero transcript:
    state_b = tmp_path / "machine-b-state"
    env_b = make_env(tmp_path, board.url, board.code, state_dir=state_b)

    listed = json.loads(run_cli(["list", "--project", "proj", "--json"], cwd=project, env=env_b).stdout)
    assert len(listed["interviews"]) == 1
    discovered = listed["interviews"][0]
    assert discovered["id"] == iv["interview_id"]
    assert discovered["state"] == "submitted"
    assert discovered["latest_submission_version"] == 1

    # Reconstruct full context + choices (not just letters) + notes + edited diagram PNG via URL.
    hist = json.loads(run_cli(["history", discovered["url"], "--json"], cwd=project, env=env_b).stdout)
    assert hist["rounds"][0]["questions"][0]["question"] == "Which transport should Grill use?"
    ans = hist["rounds"][0]["latest_submission"]["answers"][0]
    assert ans["selected_option"] == "A"
    assert ans["selected_label"] == "Portable CLI"
    assert ans["selected_detail"] == "Explicit five-command CLI with durable submissions."
    assert ans["note"] == "Go with portable CLI"
    assert Path(hist["downloaded_images"][0]["local_path"]).read_bytes() == EDITED_PNG

    # Wait works by BOTH URL and ID on the fresh machine and returns immediately.
    waited_by_url = json.loads(run_cli(["wait", discovered["url"], "--json"], cwd=project, env=env_b).stdout)
    waited_by_id = json.loads(run_cli(["wait", discovered["id"], "--json"], cwd=project, env=env_b).stdout)
    assert waited_by_url["submission_version"] == 1
    assert waited_by_id["submission_id"] == waited_by_url["submission_id"]
    assert Path(waited_by_id["downloaded_images"][0]["local_path"]).read_bytes() == EDITED_PNG

    # Fresh machine writes Round 2 to the recreated round_json and publishes under a different provider.
    Path(waited_by_id["round_json"]).write_text(json.dumps(make_round("<p>Round 2 from Codex</p>")), encoding="utf-8")
    r2 = run_cli(
        [
            "publish", discovered["id"],
            "--after-round", waited_by_id["round_id"],
            "--after-version", str(waited_by_id["submission_version"]),
            "--provider", "codex",
            "--json",
        ],
        cwd=project,
        env=env_b,
    )
    assert r2.returncode == 0, r2.stderr
    r2_data = json.loads(r2.stdout)
    assert r2_data["round_number"] == 2
    assert r2_data["provider"] == "codex"
