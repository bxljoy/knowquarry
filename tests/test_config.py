import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from knowquarry import config


def sample(tmp_path, **changes):
    return config.Config(workspace=tmp_path / "ws", **changes)


def test_round_trip_and_private_file(tmp_path):
    location = tmp_path / "cfg" / "config.toml"
    cfg = sample(
        tmp_path, runtime="codex", model="gpt-6.2-sol", output_language="zh-CN"
    )
    config.save(cfg, location)
    assert config.load(location) == cfg
    assert stat.S_IMODE(location.stat().st_mode) == 0o600
    assert stat.S_IMODE(location.parent.stat().st_mode) == 0o700
    assert "never authorize" in location.read_text()


def test_missing_config_is_none(tmp_path):
    assert config.load(tmp_path / "absent.toml") is None


def test_never_overwrites_without_confirmation(tmp_path):
    location = tmp_path / "config.toml"
    config.save(sample(tmp_path), location)
    original = location.read_bytes()
    with pytest.raises(config.ConfigError, match="already exists"):
        config.save(sample(tmp_path, profile="ai-engineering"), location)
    assert location.read_bytes() == original
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]
    config.save(
        sample(tmp_path, profile="ai-engineering"), location, replace_existing=True
    )
    assert config.load(location).profile == "ai-engineering"


@pytest.mark.parametrize(
    "text",
    [
        'version = 1\nworkspace = "/w"\napi_key = "secret"\n',
        'version = 1\nworkspace = "/w"\n[analysis]\ntoken = "secret"\n',
        'version = 2\nworkspace = "/w"\n',
        'version = 1\nworkspace = "relative"\n',
        'version = 1\nworkspace = "/w"\n[analysis]\nruntime = "codex"\nmodel = "bad identifier"\n',
        'version = 1\nworkspace = "/w"\n[analysis]\ntimeout_seconds = 5000\n',
        'version = 1\nworkspace = "/w"\n[analysis]\nprofile = "unknown"\n',
        'version = 1\nworkspace = "/w"\n[analysis]\noutput_language = "en; rm -rf"\n',
        'version = 1\nworkspace = "/w"\n[notes]\neditor = "code --arbitrary"\n',
        "not toml = = =",
    ],
)
def test_rejects_invalid_or_secret_fields(tmp_path, text):
    location = tmp_path / "config.toml"
    location.write_text(text)
    with pytest.raises(config.ConfigError):
        config.load(location)


def test_escapes_unusual_paths(tmp_path):
    cfg = config.Config(workspace=tmp_path / 'quote" back\\slash ünï')
    location = tmp_path / "config.toml"
    config.save(cfg, location)
    assert config.load(location) == cfg


def test_refuses_symlinked_config(tmp_path):
    real = tmp_path / "real.toml"
    config.save(sample(tmp_path), real)
    link = tmp_path / "config.toml"
    link.symlink_to(real)
    with pytest.raises(config.ConfigError, match="symlink"):
        config.load(link)


def test_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.path() == tmp_path / "knowquarry" / "config.toml"
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert config.path() == Path.home() / ".config" / "knowquarry" / "config.toml"


def run_cli(tmp_path, *args, env=None):
    environment = {
        **os.environ,
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
        **(env or {}),
    }
    environment.pop("KNOWQUARRY_NO_UI", None)
    return subprocess.run(
        ["knowquarry", *args],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
        stdin=subprocess.DEVNULL,
    )


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_cli_version_uses_metadata_without_opening_a_workspace(
    flag, monkeypatch, capsys
):
    from importlib import metadata

    from knowquarry import cli

    def unexpected(*args, **kwargs):
        pytest.fail("Version flags must not open a workspace or start the TUI")

    monkeypatch.setattr(metadata, "version", lambda name: {"knowquarry": "9.8.7"}[name])
    monkeypatch.setattr(cli.config, "load", unexpected)
    monkeypatch.setattr(cli.config, "default_workspace", unexpected)
    monkeypatch.setattr(cli.sqlite3, "connect", unexpected)
    monkeypatch.setattr(cli, "launch", unexpected)
    monkeypatch.setattr(sys, "argv", ["knowquarry", flag])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 0
    assert tuple(capsys.readouterr()) == ("knowquarry 9.8.7\n", "")


def test_no_arguments_without_terminal_prints_help(tmp_path):
    result = run_cli(tmp_path)
    assert result.returncode == 2
    assert "setup wizard" in result.stderr and "Traceback" not in result.stderr
    assert not (tmp_path / "xdg").exists()


@pytest.mark.parametrize("command", ["setup", "ui"])
def test_ui_commands_refuse_without_terminal(tmp_path, command):
    result = run_cli(tmp_path, command)
    assert result.returncode == 2 and "needs a terminal" in result.stderr


@pytest.mark.parametrize("command", [[], ["ui"], ["setup"]])
def test_workspace_option_reaches_the_ui(tmp_path, monkeypatch, command):
    from knowquarry import cli, ui

    calls = []
    monkeypatch.setattr(cli, "interactive", lambda: True)
    monkeypatch.setattr(ui, "run", lambda *args: calls.append(args) or 0)
    monkeypatch.setattr(
        sys, "argv", ["knowquarry", "--workspace", str(tmp_path), *command]
    )
    assert cli.main() == 0
    assert calls == [("setup" if command == ["setup"] else "auto", tmp_path)]


def test_workspace_option_alone_without_terminal_prints_help(tmp_path):
    result = run_cli(tmp_path, "--workspace", str(tmp_path / "ws"))
    assert result.returncode == 2 and "setup wizard" in result.stderr
    assert not (tmp_path / "ws").exists()


def test_subcommands_do_not_import_textual(tmp_path):
    code = (
        "import sys; from knowquarry import cli; sys.argv=['knowquarry','--workspace',"
        f"{str(tmp_path / 'ws')!r},'doctor']; cli.main(); print('textual' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.stdout.strip().endswith("False"), result.stderr


def test_workspace_falls_back_to_config_only(tmp_path):
    configured = tmp_path / "configured"
    config.save(
        config.Config(workspace=configured, runtime="codex", model="m1"),
        tmp_path / "xdg" / "knowquarry" / "config.toml",
    )
    source = tmp_path / "talk.txt"
    source.write_text("A short talk.")
    result = run_cli(tmp_path, "import", str(source))
    assert result.returncode == 0, result.stderr
    assert (configured / "sources" / "local").is_dir()
    # A saved remote runtime never authorizes remote analysis: the CLI default stays mock.
    key = __import__("json").loads(result.stdout)["source_id"]
    result = run_cli(tmp_path, "analyze", key)
    assert result.returncode == 0, result.stderr
    assert '"runtime": "mock"' in result.stdout
    assert not (configured / ".knowquarry").exists()
    # An explicit flag wins.
    other = tmp_path / "flag"
    assert (
        run_cli(tmp_path, "--workspace", str(other), "import", str(source)).returncode
        == 0
    )
    assert (other / "sources").is_dir()


def test_invalid_config_is_a_clear_error(tmp_path):
    location = tmp_path / "xdg" / "knowquarry" / "config.toml"
    location.parent.mkdir(parents=True)
    location.write_text("version = 9\n")
    result = run_cli(tmp_path, "doctor")
    assert result.returncode == 2 and "Unsupported" in result.stderr
