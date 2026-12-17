"""Offline tests for the confirmed yt-dlp installation. A fake uv installs a fake yt-dlp.

Nothing real is installed and no network is used.
"""

import json
import os
import shlex
import sys
import threading
import time

import pytest
from test_youtube import FAKE, HEADER, info, script

from knowquarry import config, install, youtube

FAKE_UV = r"""#!{python}
import json, sys, time
from pathlib import Path

here = Path(__file__).parent
scenario = json.loads((here / "uv.json").read_text())
with (here / "uv-calls.jsonl").open("a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
target = Path(scenario["bin"])
if sys.argv[1:] == ["tool", "dir", "--bin"]:
    print(target)
    sys.exit(0)
if sys.argv[1:] != ["tool", "install", "yt-dlp[default]"]:
    sys.exit(64)
print("Resolved 12 packages")
sys.stdout.flush()
time.sleep(scenario.get("sleep", 0))
if scenario.get("fail"):
    print("error: network unreachable", file=sys.stderr)
    sys.exit(2)
target.mkdir(parents=True, exist_ok=True)
(target / "yt-dlp").write_text(scenario["ytdlp"])
(target / "yt-dlp").chmod(0o755)
print("Installed 1 executable: yt-dlp")
"""


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """PATH with a fake uv and node; yt-dlp absent until the fake uv installs it."""
    path_bin = tmp_path / "bin"
    path_bin.mkdir()
    script(path_bin / "uv", FAKE_UV.replace("{python}", sys.executable))
    script(path_bin / "node", "#!/bin/sh\necho v22.11.0\n")
    monkeypatch.setenv("PATH", f"{path_bin}{os.pathsep}/usr/bin{os.pathsep}/bin")

    def configure(target=path_bin, **scenario):
        ytdlp = FAKE.replace("{python}", sys.executable).replace(
            "here = Path(__file__).parent", f"here = Path({str(path_bin)!r})"
        )
        (path_bin / "scenario.json").write_text(
            json.dumps(
                {"header": HEADER.format(runtimes="node-22.11.0"), "info": info(["en"])}
            )
        )
        (path_bin / "uv.json").write_text(
            json.dumps({"bin": str(target), "ytdlp": ytdlp, **scenario})
        )
        return path_bin

    return configure


def uv_calls(path_bin):
    log = path_bin / "uv-calls.jsonl"
    return (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )


def test_plan_is_one_fixed_command_offered_only_when_missing(tools, monkeypatch):
    path_bin = tools()
    plan = install.ytdlp_plan()
    assert plan.argv == (str(path_bin / "uv"), "tool", "install", "yt-dlp[default]")
    assert plan.command == shlex.join(plan.argv)
    assert plan.command.endswith("tool install 'yt-dlp[default]'")
    # Any yt-dlp on PATH, even an outdated one, is never replaced.
    outdated = youtube.Tooling(executable="/x/yt-dlp", accepts_options=False)
    assert install.ytdlp_plan(outdated) is None
    # Without uv nothing is offered; the manual instructions remain.
    (path_bin / "uv").unlink()
    assert install.ytdlp_plan(youtube.Tooling()) is None
    assert "uv tool install 'yt-dlp[default]'" in install.MANUAL
    assert not uv_calls(path_bin)  # Planning runs nothing.


def test_confirmed_install_streams_output_and_verifies(tools):
    path_bin = tools()
    plan = install.ytdlp_plan()
    lines = []
    code = install.run(plan, lines.append)
    assert code == 0
    assert lines == ["Resolved 12 packages", "Installed 1 executable: yt-dlp"]
    outcome = install.verify(plan, code)
    assert outcome.ok and outcome.message == "yt-dlp 2026.12.12 is installed and ready."
    assert outcome.tooling.runtime.name == "node"
    assert uv_calls(path_bin) == [["tool", "install", "yt-dlp[default]"]]
    # Afterwards it counts as installed, so nothing is offered again.
    assert install.ytdlp_plan() is None


def test_install_outside_path_is_not_reported_as_success(tools, tmp_path):
    hidden = tmp_path / "uv-tools-bin"
    path_bin = tools(target=hidden)
    plan = install.ytdlp_plan()
    code = install.run(plan, lambda _line: None)
    outcome = install.verify(plan, code)
    assert code == 0 and not outcome.ok
    assert str(hidden) in outcome.message and "uv tool update-shell" in outcome.message
    assert "doesn't change PATH" in outcome.message
    assert os.environ["PATH"].split(os.pathsep)[0] == str(path_bin)  # PATH untouched.


def test_failed_install_reports_exit_code(tools):
    tools(fail=True)
    plan = install.ytdlp_plan()
    lines = []
    code = install.run(plan, lines.append)
    outcome = install.verify(plan, code)
    assert code == 2 and not outcome.ok
    assert "exit code 2" in outcome.message
    assert "error: network unreachable" in lines


def test_cancel_and_timeout_stop_the_installer(tools):
    tools(sleep=30)
    plan = install.ytdlp_plan()
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(install.Cancelled):
        install.run(plan, lambda _line: None, cancel)
    with pytest.raises(TimeoutError):
        install.run(plan, lambda _line: None, timeout=0.5)
    assert time.monotonic() - started < 10
    assert not youtube.detect().installed


def test_youtube_preference_round_trips_and_old_configs_load(tmp_path):
    location = tmp_path / "config.toml"
    location.write_text('version = 1\nworkspace = "/w"\n[analysis]\nruntime = "mock"\n')
    assert config.load(location).youtube is False  # Saved before this setting existed.
    saved = config.Config(workspace=tmp_path, youtube=True)
    config.save(saved, location, replace_existing=True)
    assert "[youtube]\nenabled = true" in location.read_text()
    assert config.load(location) == saved
    for bad in ('[youtube]\nenabled = "yes"\n', "[youtube]\ninstall = true\n"):
        location.write_text(f'version = 1\nworkspace = "/w"\n{bad}')
        with pytest.raises(config.ConfigError):
            config.load(location)


def test_doctor_reports_the_next_step():
    assert (
        youtube.Tooling().as_dict()["next_step"] == "uv tool install 'yt-dlp[default]'"
    )
    old = youtube.Tooling(executable="/x", accepts_options=False).as_dict()
    assert "upgrade" in old["next_step"] and not old["ready"]
    good = youtube.Tooling(executable="/x", accepts_options=True).as_dict()
    assert good["ready"] and good["next_step"] is None
