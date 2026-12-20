"""Choosing an engine and its settings: the same answer on every screen, and no switching."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace

import pytest
from test_batch import bench  # noqa: F401
from test_ui import drive, next_step, probes, text
from textual.widgets import Button, Input, RadioButton, Select, Static

from knowquarry import batch, claude_code, config, engines, services
from knowquarry.batch_ui import ReviewBatch
from knowquarry.library_ui import ConfirmAnalysis
from knowquarry.ui import DashboardScreen, KnowQuarryApp, SetupScreen

CLAUDE = {"installed": True, "version": "2.1.353", "supported": True, "key": True}
OPUS = "claude-opus-5-5"
NOT_READY = engines.Readiness(False, "It isn't ready.", "Fix it.")


# Readiness and defaults


@pytest.mark.parametrize(
    ("key", "facts", "ready", "words"),
    [
        ("codex", {"installed": True, "login": "chatgpt"}, True, "ChatGPT"),
        ("codex", {"installed": True, "login": "api_key"}, False, "never bills"),
        ("codex", {"installed": True, "login": "signed_out"}, False, "codex login"),
        ("codex", {"installed": True, "login": "unknown"}, False, "Couldn't check"),
        ("codex", {"installed": False}, False, "isn't installed"),
        ("claude-code", CLAUDE, True, "only known when an analysis runs"),
        ("claude-code", CLAUDE | {"key": False}, False, "ANTHROPIC_API_KEY isn't set"),
        (
            "claude-code",
            CLAUDE | {"supported": False, "version": "2.1.200 (Claude Code)"},
            False,
            "2.1.200 is too old. Update it to 2.1.285",
        ),
        (
            "claude-code",
            CLAUDE | {"supported": False, "version": None},
            False,
            "Couldn't read",
        ),
        ("claude-code", {}, False, "isn't installed"),
    ],
)
def test_readiness(key, facts, ready, words):
    state = engines.readiness(key, facts)
    assert state.ready is ready and words in str(state)


def test_only_a_single_ready_engine_is_suggested():
    assert engines.suggest(["codex"]) == "codex"
    assert engines.suggest(["claude-code"]) == "claude-code"
    assert engines.suggest(["codex", "claude-code"]) is None
    assert engines.suggest([]) == "mock"


def test_new_setup_defaults():
    claude, codex = engines.ENGINES["claude-code"], engines.ENGINES["codex"]
    assert claude.default_model == OPUS
    assert "medium" in engines.model_efforts("claude-code", OPUS)
    assert codex.default_model is None  # Unchanged.
    # Every model offered for Claude has known effort levels.
    assert all(engines.model_efforts("claude-code", m) for m in claude.models)
    assert engines.model_efforts("mock", None) == ()


@pytest.mark.parametrize(
    ("saved", "levels", "value", "asks"),
    [
        (None, ("low", "medium"), "medium", False),
        (None, ("low", "high"), "", False),
        (None, (), "", False),
        ("high", ("medium", "high"), "high", False),
        ("default", ("medium", "high"), "", False),
        ("default", (), "", False),
        ("max", ("medium", "high"), engines.CHOOSE, True),
        ("high", (), engines.CHOOSE, True),
    ],
)
def test_an_unsupported_effort_is_never_replaced_silently(saved, levels, value, asks):
    options, chosen, note = engines.effort_choice(saved, levels)
    assert chosen == value and value in {v for _, v in options}
    assert bool(note) is asks


@pytest.mark.parametrize("text_", ["", "x", "0", "-1", "nan", "inf"])
def test_budget_must_be_positive_and_finite(text_):
    assert engines.budget(text_) is None
    assert engines.budget("0.5") == 0.5


def test_claude_detection_reads_only_version_and_key_presence(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    log = tmp_path / "log"
    fake.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps([sys.argv[1:], sorted(os.environ)]) + '\\n')\n"
        "print('2.1.353 (Claude Code)')\n"
    )
    fake.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-secret")
    found = claude_code.detect()
    assert found == CLAUDE | {"version": "2.1.353 (Claude Code)"}
    (call,) = [json.loads(line) for line in log.read_text().splitlines()]
    assert call[0] == ["--version"] and "ANTHROPIC_API_KEY" not in call[1]
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert not engines.detect("claude-code").ready
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    assert "isn't installed" in str(engines.detect("claude-code"))


def test_doctor_reports_engines_without_secrets(tmp_path):
    result = subprocess.run(
        ["knowquarry", "--workspace", str(tmp_path / "ws"), "doctor"],
        capture_output=True,
        text=True,
        check=True,
        env={
            "PATH": os.pathsep.join([str(tmp_path), os.path.dirname(sys.executable)]),
            "HOME": str(tmp_path),
            "ANTHROPIC_API_KEY": "fixture-secret",
        },
    )
    found = json.loads(result.stdout)["analysis_engines"]
    assert set(found) == {"codex", "claude-code"}
    assert not found["codex"]["ready"] and found["codex"]["hint"]
    assert "fixture-secret" not in result.stdout + result.stderr


# Configuration


def test_effort_is_saved_only_when_chosen(tmp_path):
    cfg = config.Config(workspace=tmp_path, runtime="claude-code", model=OPUS)
    # Versions up to 0.3.0 reject the key, so the recommended effort doesn't write it.
    assert "reasoning_effort" not in config.dumps(cfg)
    for effort in ("high", "default"):
        chosen = cfg.with_(reasoning_effort=effort)
        assert config.parse(config.dumps(chosen)) == chosen
    with pytest.raises(config.ConfigError):
        cfg.with_(reasoning_effort="enormous")


# Setup


def fill(tmp_path):
    async def to_engine(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "engine"

    return to_engine


async def finish(app, pilot):
    while app.screen.query_one("#steps").current != "review":
        await next_step(app, pilot)
    app.screen.query_one("#save", Button).press()
    await pilot.pause()
    if not isinstance(app.screen, (SetupScreen, DashboardScreen)):
        app.screen.query_one("#replace", Button).press()
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()


def setup_app(tmp_path, fake, **saved):
    location = tmp_path / "config.toml"
    if saved:
        (tmp_path / "ws").mkdir()
        config.save(config.Config(workspace=tmp_path / "ws", **saved), location)
    fake = replace(fake, efforts=engines.model_efforts)
    return KnowQuarryApp("setup", config_path=location, probes=fake), location


def pressed(app):
    return app.screen.engine()


def test_claude_only_is_preselected_with_opus_at_medium(tmp_path):
    fake, _ = probes(installed=False, login="unavailable", claude=CLAUDE)
    app, location = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) == "claude-code"
        await next_step(app, pilot)
        assert app.screen.query_one("#model-choice", Select).value == OPUS
        await app.workers.wait_for_complete()
        await pilot.pause()
        picker = app.screen.query_one("#model-effort", Select)
        assert picker.display and picker.value == engines.RECOMMENDED
        # What the user sees, not only the value behind it.
        shown = picker.query_one("SelectCurrent #label", Static)
        assert str(shown.render()) == "Medium (recommended)"
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        summary = text(app, "#summary")
        for part in (
            "Claude Code, Anthropic",
            OPUS,
            "Medium",
            "ANTHROPIC_API_KEY",
            "budget",
        ):
            assert part in summary
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.runtime, saved.model, saved.reasoning_effort) == (
        "claude-code",
        OPUS,
        None,
    )


def test_both_ready_asks_once(tmp_path):
    fake, _ = probes(claude=CLAUDE)
    app, location = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) is None
        assert "both ready" in text(app, "#engine-status")
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "engine"
        assert "Choose" in text(app, "#error")
        app.screen.query_one("#engine-codex", RadioButton).value = True
        await pilot.pause()
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.runtime, saved.model) == ("codex", None)


def test_neither_ready_offers_help_and_preview(tmp_path):
    fake, _ = probes(login="signed_out", claude=CLAUDE | {"key": False})
    app, _ = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) == "mock"
        status = text(app, "#engine-status")
        assert "codex login" in status and "ANTHROPIC_API_KEY isn't set" in status
        assert app.screen.query_one("#sign-in").display

    asyncio.run(drive(app, steps))


@pytest.mark.parametrize(
    ("saved", "found"),
    [
        # The other engine is ready each time.
        (
            {"runtime": "codex", "model": "codex-test"},
            {"installed": False, "login": "unavailable", "claude": CLAUDE},
        ),
        (
            {"runtime": "claude-code", "model": "opus"},
            {"claude": CLAUDE | {"key": False}},
        ),
        ({"runtime": "claude-code"}, {"claude": {}}),
        ({"runtime": "claude-code", "model": OPUS, "reasoning_effort": "high"}, {}),
        ({"runtime": "claude-code", "model": OPUS, "reasoning_effort": "default"}, {}),
        ({"runtime": "mock"}, {"claude": CLAUDE}),
    ],
)
def test_saved_settings_survive_settings_unchanged(tmp_path, saved, found):
    fake, _ = probes(**found)
    app, location = setup_app(tmp_path, fake, **saved)
    before = location.read_bytes()

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) == saved["runtime"]
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    assert location.read_bytes() == before


def test_changing_effort_and_model_in_settings(tmp_path):
    fake, _ = probes(claude=CLAUDE)
    app, location = setup_app(
        tmp_path, fake, runtime="claude-code", model=OPUS, reasoning_effort="high"
    )

    async def settled(app, pilot):
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        await next_step(app, pilot)
        await settled(app, pilot)
        picker = app.screen.query_one("#model-effort", Select)
        assert picker.value == "high"
        # Another model starts from the recommended effort.
        app.screen.query_one("#model-choice", Select).value = "claude-sonnet-5-5"
        await settled(app, pilot)
        assert picker.display and picker.value == engines.RECOMMENDED
        picker.value = "max"
        await settled(app, pilot)
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.model, saved.reasoning_effort) == ("claude-sonnet-5-5", "max")


def test_dashboard_names_the_configured_engine_only(tmp_path):
    fake, _ = probes(login="signed_out", claude=CLAUDE)
    app, _ = setup_app(tmp_path, fake, runtime="claude-code", model="opus")
    app.start = "auto"

    async def ready(app, _pilot):
        shown = text(app, "#settings")
        assert "Claude Code, Anthropic" in shown and "opus" in shown
        assert "Everything needed is in place" in text(app, "#health")

    asyncio.run(drive(app, ready))
    fake, _ = probes(claude=CLAUDE | {"key": False})
    app.probes = replace(fake, efforts=engines.model_efforts)
    app2 = KnowQuarryApp(config_path=tmp_path / "config.toml", probes=app.probes)

    async def unready(app, _pilot):
        assert "ANTHROPIC_API_KEY isn't set" in text(app, "#health")

    asyncio.run(drive(app2, unready))


# Single analysis and batches


def library(bench, tmp_path, levels=None, state=None, **settings):  # noqa: F811
    location = tmp_path / "config.toml"
    cfg = config.Config(workspace=bench.root, **settings)
    config.save(cfg, location, replace_existing=True)
    fake, _ = probes()
    fake = replace(
        fake,
        efforts=engines.model_efforts if levels is None else lambda *_: levels,
        readiness=lambda _key: state or engines.Readiness(True, "Ready."),
    )
    return KnowQuarryApp(config_path=location, probes=fake), cfg


async def opened(app, pilot, screen):
    result = []
    app.push_screen(screen, result.append)
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()
    return result


@pytest.mark.parametrize(
    ("settings", "effort"),
    [
        ({"runtime": "claude-code", "model": OPUS}, "medium"),
        ({"runtime": "claude-code", "model": OPUS, "reasoning_effort": "high"}, "high"),
        (
            {"runtime": "claude-code", "model": OPUS, "reasoning_effort": "default"},
            None,
        ),
        ({"runtime": "claude-code", "model": "opus"}, None),
        ({"runtime": "claude-code"}, None),
        ({"runtime": "codex"}, None),
    ],
)
def test_single_and_batch_request_the_same(bench, tmp_path, settings, effort):  # noqa: F811
    (sid,) = bench.add("a")
    app, cfg = library(bench, tmp_path, **settings)
    levels = engines.model_efforts if settings["runtime"] != "codex" else lambda *_: ()
    app.probes = replace(app.probes, efforts=levels)
    claude = settings["runtime"] == "claude-code"

    async def steps(app, pilot):
        (source,) = services.list_sources(bench.root)
        one = await opened(app, pilot, ConfirmAnalysis(source, cfg))
        shown = text(app, "#consent-details")
        if claude:
            app.screen.query_one("#analysis-budget", Input).value = "0.5"
        app.screen.query_one("#consent-send", Button).press()
        await pilot.pause()

        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        if claude:
            app.screen.query_one("#review-cost", Input).value = "0.5"
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
        reviewed = app.screen.reviewed
        assert one[0] == reviewed.settings.request(sid)
        assert reviewed.settings.reasoning_effort == effort
        details = text(app, "#review-details")
        for line in ("Provider:", "Sign-in:", "Requested model:"):
            (found,) = [x for x in shown.splitlines() if x.startswith(line)]
            assert found in details
        assert f"Requested effort: {engines.effort_label(effort)}" in details

    asyncio.run(drive(app, steps))
    assert bench.calls == []


@pytest.mark.parametrize("runtime", ["codex", "claude-code"])
def test_nothing_can_be_sent_while_the_engine_is_not_ready(bench, tmp_path, runtime):  # noqa: F811
    (sid,) = bench.add("a")
    app, cfg = library(bench, tmp_path, levels=(), state=NOT_READY, runtime=runtime)

    async def steps(app, pilot):
        (source,) = services.list_sources(bench.root)
        await opened(app, pilot, ConfirmAnalysis(source, cfg))
        assert "It isn't ready. Fix it." in text(app, "#consent-status")
        assert app.screen.query_one("#consent-send", Button).disabled
        app.screen.action_cancel()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        if runtime == "claude-code":
            app.screen.query_one("#review-cost", Input).value = "0.5"
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
        assert "It isn't ready. Fix it." in text(app, "#review-status")
        assert app.screen.query_one("#review-send", Button).disabled

    asyncio.run(drive(app, steps))


def test_an_unsupported_saved_effort_has_to_be_chosen_again(bench, tmp_path):  # noqa: F811
    (sid,) = bench.add("a")
    app, cfg = library(
        bench,
        tmp_path,
        levels=("low", "medium"),
        runtime="codex",
        model="codex-test",
        reasoning_effort="max",
    )

    async def steps(app, pilot):
        (source,) = services.list_sources(bench.root)
        one = await opened(app, pilot, ConfirmAnalysis(source, cfg))
        assert "Your saved effort, Max, isn't available" in text(app, "#effort-note")
        app.screen.query_one("#consent-send", Button).press()
        await pilot.pause()
        assert "Choose an effort" in text(app, "#consent-error") and not one
        app.screen.query_one("#analysis-effort", Select).value = "low"
        app.screen.query_one("#consent-send", Button).press()
        await pilot.pause()
        assert one[0].reasoning_effort == "low"

        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        assert "Your saved effort, Max" in text(app, "#review-status")
        assert app.screen.reviewed is None

    asyncio.run(drive(app, steps))


def test_a_paused_batch_keeps_its_engine_and_settings(bench, tmp_path):  # noqa: F811
    ids = bench.add("a", "b")
    bench.plan(a="quota")
    paused = bench.run(bench.review(ids))
    assert paused.state == "paused"
    asked = []
    app, cfg = library(bench, tmp_path, runtime="claude-code", model=OPUS)

    def readiness(key):
        asked.append(key)
        return engines.Readiness(True, "Ready.")

    app.probes = replace(app.probes, readiness=readiness)

    async def steps(app, pilot):
        await opened(app, pilot, ReviewBatch(cfg, paused=bench.saved()))
        assert asked == ["codex"]
        assert app.screen.reviewed.settings == bench.settings
        details = text(app, "#review-details")
        assert "OpenAI via Codex" in details and "Settings have changed" in details

    asyncio.run(drive(app, steps))
    assert batch.saved(bench.root).batch.settings == bench.settings
