"""Unfinished ship remains source-only and has no stale archived dependencies."""
from pathlib import Path
from harness_cli.cli import main
from harness_cli.manifest import discover, load_tool


def test_ship_is_unavailable_without_installing_anything(tmp_path, monkeypatch, capsys):
    root = Path(__file__).resolve().parents[2]
    ship_dir = root / "harness/in-progress/ship"
    assert (ship_dir / "harness.toml").is_file()
    available = discover()
    assert "ship" not in available
    ship = load_tool(ship_dir)
    dep_names = {dependency.name for dependency in ship.dependencies}
    assert "test-workflows" not in dep_names
    assert dep_names <= available.keys()
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert main(["install", "ship", "--root", str(tmp_path), "--platform", "claude", "--json"]) == 1
    capsys.readouterr()
    assert not (tmp_path / ".claude").exists()
    assert not (tmp_path / "state/receipts.json").exists()
