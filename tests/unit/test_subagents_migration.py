"""Tests for the explicit release boundary; ordinary catalogue remains backward compatible."""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
from argparse import Namespace

import pytest
from subagents_runtime import legacy

from harness_cli import host_actions
from harness_cli.manifest import ManifestError, discover, load_tool


def local_manifest(path, content=b"test-wheel"):
    path.mkdir()
    wheel = path / "example.whl"
    wheel.write_bytes(content)
    (path / "harness.toml").write_text(
        'name="example"\nversion="1.0.0"\ndescription="fixture"\n'
        '[platforms.pi]\nstatus="supported"\n'
        '[[actions]]\ntype="uv-tool"\npackage="example"\nlocal_wheel="example.whl"\n'
        f'sha256="{hashlib.sha256(content).hexdigest()}"\n',
        encoding="utf-8",
    )
    return wheel


def test_local_wheel_rejects_ordinary_discovery_and_tampered_artifacts(tmp_path):
    pkg = tmp_path / "example"
    wheel = local_manifest(pkg)
    with pytest.raises(ManifestError, match="explicit --local"):
        load_tool(pkg)
    (action,) = load_tool(pkg, local=True).actions
    prepared = host_actions.prepare(action)
    wheel.write_bytes(b"replaced after planning")
    with pytest.raises(host_actions.HostActionError, match="SHA-256"):
        host_actions.apply(prepared)


def test_preview_rejects_unbound_uv_environment(tmp_path, monkeypatch):
    pkg = tmp_path / "example"
    local_manifest(pkg)
    manifest = pkg / "harness.toml"
    with manifest.open("a", encoding="utf-8") as file:
        file.write("bound_tool_dir=" + json.dumps(str(tmp_path / "owned-tools")) + "\n")
    for key in ("UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "HARNESS_STATE_DIR"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ManifestError, match="bound UV_TOOL_DIR"):
        load_tool(pkg, local=True)
    for key, name in (
        ("UV_TOOL_DIR", "owned-tools"),
        ("UV_TOOL_BIN_DIR", "bin"),
        ("HARNESS_STATE_DIR", "state"),
    ):
        monkeypatch.setenv(key, str(tmp_path / name))
    assert len(load_tool(pkg, local=True).actions) == 1


def test_overlay_preserves_original_pins_and_requires_opt_in(tmp_path):
    pkg = tmp_path / "harness/example"
    pkg.parent.mkdir()
    local_manifest(pkg)
    assert set(discover(local=tmp_path)) == {"example"}
    marker = tmp_path / ".harness-catalogue-overlay"
    marker.write_text("bundled-v1")
    assert (
        discover(local=tmp_path)["subagents"].actions == discover()["subagents"].actions
    )
    marker.write_text("future-format")
    with pytest.raises(ManifestError, match="unsupported"):
        discover(local=tmp_path)


def test_recovery_never_creates_legacy_state(tmp_path, monkeypatch):
    state = tmp_path / "absent"
    monkeypatch.setenv("HARNESS_STATE_DIR", str(state))
    with pytest.raises(ValueError, match="nothing created"):
        legacy.run(Namespace(operation="inspect"))
    assert not state.exists()


def test_recovery_snapshot_sees_committed_wal_and_never_replaces_files(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path))
    db = tmp_path / "sessions.sqlite3"
    dest = tmp_path / "private.sqlite3"
    with contextlib.closing(sqlite3.connect(db)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.executescript(
            "CREATE TABLE requests(state,reply); CREATE TABLE sessions(native); CREATE TABLE executions(id);"
        )
        writer.execute(
            "INSERT INTO requests VALUES ('succeeded','fixture-private-text')"
        )
        writer.execute("INSERT INTO sessions VALUES ('fixture-private-id')")
        writer.commit()
        assert legacy.run(Namespace(operation="inspect")) == 0
        assert json.loads(capsys.readouterr().out)["by_request_state"] == {
            "succeeded": 1
        }
        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / ".git").touch()
        with pytest.raises(ValueError, match="outside version-controlled"):
            legacy.run(Namespace(operation="export", output=repo / "secret.sqlite3"))
        assert not (repo / "secret.sqlite3").exists()
        assert legacy.run(Namespace(operation="export", output=dest)) == 0
        assert "fixture-private" not in capsys.readouterr().out
        with pytest.raises(ValueError, match="never replaced"):
            legacy.run(Namespace(operation="export", output=dest))
        with contextlib.closing(
            sqlite3.connect(dest.as_uri() + "?mode=ro", uri=True)
        ) as snapshot:
            assert list(writer.iterdump()) == list(snapshot.iterdump())
