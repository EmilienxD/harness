import pytest

from agent_launcher.cli import ConfigurationError, initialize, main, render_settings


def test_legacy_config_and_explicit_provider_override(tmp_path, monkeypatch):
    initialize(tmp_path)
    root = tmp_path / ".harness/agent-launcher"
    starter = root / "antigravity/config.toml"
    starter.write_text('model = "local default"\n', encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert render_settings(provider="antigravity") == '--model "local default"\n'
    config = root / "config.py"
    with config.open("a", encoding="utf-8") as file:
        file.write("\nbase = configure\ndef configure():\n"
                   "    from dataclasses import replace\n"
                   "    return replace(base(), antigravity=LaunchOptions(settings={'effort': 'high'}))\n")
    assert render_settings(provider="antigravity") == '--effort "high"\n'
    (nested / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="not enabled"):
        main(["acp"], provider="antigravity")


@pytest.mark.parametrize("body", ['effort = "bogus"', 'model = 42', 'other = 1', 'model = ['])
def test_agh_errors_name_sidecar_and_do_not_leak_values(tmp_path, monkeypatch, body):
    initialize(tmp_path)
    starter = tmp_path / ".harness/agent-launcher/antigravity/config.toml"
    starter.write_text(body, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigurationError) as err:
        main([], provider="antigravity")
    assert str(starter) in str(err.value)
    assert body not in str(err.value)


@pytest.mark.parametrize("args", [
    ["acp", "--stdio"], ["--no-server", "acp", "--stdio"], ["help", "acp"], ["--help"],
    ["--version"], ["models"],
])
def test_subcommands_never_inherit_session_flags(tmp_path, monkeypatch, args):
    initialize(tmp_path)
    (tmp_path / ".harness/agent-launcher/antigravity/config.toml").write_text('effort = "low"', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    seen = []
    monkeypatch.setattr("agent_launcher.cli._run_child", lambda argv: seen.extend(argv) or 0)
    assert main(args, provider="antigravity") == 0
    assert seen == ["agy", *args]
