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

from knowquarry import batch, config, engines, services
from knowquarry.batch_ui import ReviewBatch
from knowquarry.library_ui import ConfirmAnalysis
from knowquarry.ui import MODEL_CUSTOM, DashboardScreen, KnowQuarryApp, SetupScreen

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
        # Whatever is installed, signed in or set.
        ("claude-code", {}, False, "no longer runs Claude Code with an API key"),
        ("claude-code", {"installed": True, "login": "pro"}, False, "no longer runs"),
        ("claude-plan", {}, False, "isn't installed"),
        (
            "claude-plan",
            {"installed": True, "supported": True, "login": "pro"},
            True,
            "signed in with your Claude Pro plan",
        ),
    ],
)
def test_readiness(key, facts, ready, words):
    state = engines.readiness(key, facts)
    assert state.ready is ready and words in str(state)


def test_only_a_single_ready_engine_is_suggested():
    assert engines.suggest(["codex"]) == "codex"
    assert engines.suggest(["claude-plan"]) == "claude-plan"
    assert engines.suggest(["codex", "claude-plan"]) is None
    assert engines.suggest([]) == engines.NONE


def test_new_setup_defaults():
    claude, codex = engines.ENGINES["claude-plan"], engines.ENGINES["codex"]
    assert claude.default_model == OPUS
    assert "medium" in engines.model_efforts("claude-plan", OPUS)
    assert codex.default_model is None  # Unchanged.
    # Every model offered for Claude has known effort levels.
    assert all(engines.model_efforts("claude-plan", m) for m in claude.models)
    assert engines.model_efforts(None, None) == ()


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
            "GEMINI_API_KEY": "fixture-gemini-secret",
        },
    )
    report = json.loads(result.stdout)
    found = report["analysis_engines"]
    assert set(found) == {"codex", "claude-plan", "antigravity"}
    # KnowQuarry never uses an `agy` from PATH, so it doesn't report one.
    assert "agy" not in report["optional_on_path"]
    assert not found["codex"]["ready"] and found["codex"]["hint"]
    assert (
        not found["antigravity"]["ready"]
        and "ADR 0009" in found["antigravity"]["detail"]
    )
    assert "fixture-secret" not in result.stdout + result.stderr
    assert "fixture-gemini-secret" not in result.stdout + result.stderr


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


def both_ready(monkeypatch):
    """Both engines signed in."""
    ready = {
        key: engines.Readiness(not engines.ENGINES[key].unavailable, f"{key} checked.")
        for key in engines.ENGINES
    }
    monkeypatch.setattr(engines, "states", lambda _found: ready)


def test_the_removed_mode_is_not_offered(tmp_path):
    fake, _ = probes(installed=False, login="unavailable")
    app, _ = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert not app.screen.query("#engine-claude-code")  # Only if it was saved.
        # Offered, but not preselected before Claude Code reports a plan.
        assert not app.screen.query_one("#engine-claude-plan", RadioButton).disabled
        assert pressed(app) == engines.NONE

    asyncio.run(drive(app, steps))


def test_both_ready_asks_once(tmp_path, monkeypatch):
    both_ready(monkeypatch)
    fake, _ = probes()
    app, location = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) is None
        assert "More than one engine is ready" in text(app, "#engine-status")
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "engine"
        assert "Choose" in text(app, "#error")
        app.screen.query_one("#engine-codex", RadioButton).value = True
        await pilot.pause()
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.runtime, saved.model) == ("codex", None)


def test_claude_needs_an_exact_model(tmp_path, monkeypatch):
    both_ready(monkeypatch)
    fake, _ = probes()
    app, _ = setup_app(tmp_path, fake, runtime="claude-plan")  # Saved without a model.

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        await next_step(app, pilot)
        choice = app.screen.query_one("#model-choice", Select)
        assert choice.value == OPUS
        assert "Provider default" not in [str(label) for label, _ in choice._options]
        for name in ("opus", "claude-fable-5-2"):
            choice.value = MODEL_CUSTOM
            await pilot.pause()
            app.screen.query_one("#model-name", Input).value = name
            await next_step(app, pilot)
            assert app.screen.query_one("#steps").current == "model"
            assert "Choose" in text(app, "#error")

    asyncio.run(drive(app, steps))


def test_neither_ready_offers_help_and_no_engine(tmp_path):
    fake, _ = probes(login="signed_out")
    app, _ = setup_app(tmp_path, fake)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) == engines.NONE
        status = text(app, "#engine-status")
        assert "codex login" in status and "API key" not in status
        assert app.screen.query_one("#sign-in").display

    asyncio.run(drive(app, steps))


@pytest.mark.parametrize(
    ("saved", "found"),
    [
        (
            {"runtime": "codex", "model": "codex-test"},
            {"installed": False, "login": "unavailable"},
        ),
        ({"runtime": "claude-code", "model": "opus"}, {}),
        ({"runtime": "claude-code"}, {"login": "signed_out"}),
        ({"runtime": "claude-code", "model": OPUS, "reasoning_effort": "high"}, {}),
        ({"runtime": "claude-code", "model": OPUS, "reasoning_effort": "default"}, {}),
        ({"runtime": None}, {}),  # No engine stays no engine, although Codex is ready.
    ],
)
def test_saved_settings_survive_settings_unchanged(tmp_path, saved, found):
    fake, _ = probes(**found)
    app, location = setup_app(tmp_path, fake, **saved)
    before = location.read_bytes()

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        assert pressed(app) == (saved["runtime"] or engines.NONE)
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    assert location.read_bytes() == before


def test_changing_effort_and_model_in_settings(tmp_path, monkeypatch):
    both_ready(monkeypatch)
    fake, _ = probes()
    app, location = setup_app(
        tmp_path, fake, runtime="claude-plan", model=OPUS, reasoning_effort="high"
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
        # What the user sees, not only the value behind it.
        shown = picker.query_one("SelectCurrent #label", Static)
        assert str(shown.render()) == "Medium (recommended)"
        picker.value = "max"
        await settled(app, pilot)
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.model, saved.reasoning_effort) == ("claude-sonnet-5-5", "max")


def test_saved_claude_settings_are_explained_and_can_be_changed(tmp_path):
    fake, _ = probes()
    app, location = setup_app(tmp_path, fake, runtime="claude-code", model="opus")
    app.start = "auto"

    async def dashboard(app, _pilot):
        shown = text(app, "#settings")
        assert "Claude Code, Anthropic" in shown and "no longer supported" in shown
        assert "no longer runs Claude Code with an API key" in text(app, "#health")

    asyncio.run(drive(app, dashboard))
    app = KnowQuarryApp("setup", config_path=location, probes=app.probes)

    async def change(app, pilot):
        await fill(tmp_path)(app, pilot)
        button = app.screen.query_one("#engine-claude-code", RadioButton)
        assert pressed(app) == "claude-code" and "no longer" in str(button.label)
        assert "Choose another engine" in text(app, "#engine-status")
        assert "model" not in app.screen.steps()
        app.screen.query_one("#engine-codex", RadioButton).value = True
        await pilot.pause()
        await finish(app, pilot)

    asyncio.run(drive(app, change))
    saved = config.load(location)
    assert (saved.runtime, saved.model) == ("codex", None)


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
        ({"model": "codex-test"}, "medium"),
        ({"model": "codex-test", "reasoning_effort": "high"}, "high"),
        ({"model": "codex-test", "reasoning_effort": "default"}, None),
        ({}, None),
    ],
)
def test_single_and_batch_request_the_same(bench, tmp_path, settings, effort):  # noqa: F811
    (sid,) = bench.add("a")
    levels = ("low", "medium", "high") if settings else ()
    app, cfg = library(bench, tmp_path, levels=levels, runtime="codex", **settings)

    async def steps(app, pilot):
        (source,) = services.list_sources(bench.root)
        one = await opened(app, pilot, ConfirmAnalysis(source, cfg))
        shown = text(app, "#consent-details")
        app.screen.query_one("#consent-send", Button).press()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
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


def test_nothing_can_be_sent_while_the_engine_is_not_ready(bench, tmp_path):  # noqa: F811
    (sid,) = bench.add("a")
    app, cfg = library(bench, tmp_path, levels=(), state=NOT_READY, runtime="codex")

    async def steps(app, pilot):
        (source,) = services.list_sources(bench.root)
        await opened(app, pilot, ConfirmAnalysis(source, cfg))
        assert "It isn't ready. Fix it." in text(app, "#consent-status")
        assert app.screen.query_one("#consent-send", Button).disabled
        app.screen.action_cancel()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        assert "It isn't ready. Fix it." in text(app, "#review-status")
        assert app.screen.query_one("#review-send", Button).disabled

    asyncio.run(drive(app, steps))


def test_saved_claude_settings_cannot_send_from_any_screen(bench, tmp_path):  # noqa: F811
    ids = bench.add("a", "b")
    # Even if a readiness check were wrong.
    app, cfg = library(bench, tmp_path, runtime="claude-code", model=OPUS)
    settings = batch.Settings("claude-code", OPUS, None, "general", "source", 20, 0.1)
    old = batch.Batch(
        "20261201T120000-0a1b2c3d",
        settings,
        [batch.Item(sid) for sid in ids],
        state=batch.BatchState.PAUSED,
        code="quota_exhausted",
    )
    batch._save(bench.root, old)

    async def steps(app, pilot):
        source = services.list_sources(bench.root)[0]
        await opened(app, pilot, ConfirmAnalysis(source, cfg))
        assert "no longer runs Claude Code" in text(app, "#consent-status")
        assert "will be sent" not in text(app, "#consent-details")
        assert app.screen.query_one("#consent-send", Button).disabled
        app.screen.action_cancel()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, ids))
        assert "Choose another engine" in text(app, "#review-status")
        assert app.screen.query_one("#review-send", Button).disabled
        app.screen.action_cancel()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, paused=batch.saved(bench.root).batch))
        assert "This batch can't continue" in text(app, "#review-status")
        details = text(app, "#review-details")
        assert "Can't be sent (2)" in details and "will be sent" not in details
        assert app.screen.query_one("#review-send", Button).disabled

    asyncio.run(drive(app, steps))
    assert batch.saved(bench.root).batch.settings == settings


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
        assert "Your saved effort, Max, isn't available" in text(app, "#consent-status")
        assert app.screen.query_one("#consent-send", Button).disabled and not one
        app.screen.query_one("#analysis-effort", Select).value = "low"
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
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
