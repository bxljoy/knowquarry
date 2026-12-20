"""Claude Code with the user's plan: gated, isolated, and never billed to an API key."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from fake_claude import SIGNED_OUT, FakeClaude, on_path, signed_in
from test_engines import drive, fill, finish, opened, pressed
from test_ui import probes, text
from textual.widgets import Button, RadioButton, Select

from knowquarry import batch, claude_plan, config, engines, runtime, services
from knowquarry.archive import Failure
from knowquarry.batch_ui import ReviewBatch
from knowquarry.library_ui import ConfirmAnalysis
from knowquarry.runtime import ErrorCode
from knowquarry.ui import KnowQuarryApp

OPUS = "claude-opus-5-5"
SECRET = "fixture-secret-never-send"
PRIVATE = (SECRET, "person@example.com", "Private Organization")
SETTINGS = batch.Settings("claude-plan", OPUS, "medium", "general", "source", 20)
LIMIT = {"api_error_status": 429, "result": "You've hit your session limit"}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    claude = FakeClaude(tmp_path / "bin")
    monkeypatch.setenv("PATH", on_path(claude))
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    return claude


@pytest.fixture
def gate_open(monkeypatch):
    monkeypatch.setattr(claude_plan, "UNAVAILABLE", None)


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    ids = []
    for name in ("one", "two", "three"):
        source = tmp_path / f"{name}.txt"
        source.write_text(f"Transcript {name}.")
        ids.append(services.import_file(root, services.ImportRequest(source, name)))
    return root.resolve(), ids


def analyze(root, source_id, **changes):
    return services.analyze_source(
        root, replace(SETTINGS, **changes).request(source_id)
    )


def record(root):
    (path,) = root.glob(".knowquarry/claude-plan/run-*/run.json")
    return json.loads(path.read_text())


# The gate


def test_the_released_gate_is_closed():
    assert claude_plan.UNAVAILABLE and engines.ENGINES["claude-plan"].unavailable


def test_nothing_is_sent_while_the_gate_is_closed(fake, library):
    root, ids = library
    with pytest.raises(Failure, match="Nothing was sent") as caught:
        analyze(root, ids[0])
    assert caught.value.code == ErrorCode.ENGINE_UNAVAILABLE
    with pytest.raises(Failure, match="Nothing was sent"):
        batch.review(root, ids, SETTINGS)
    forged = batch.Review(SETTINGS, (batch.ReviewItem(ids[0], "x", "send", "0" * 64),))
    with pytest.raises(Failure, match="Nothing was sent"):
        batch.run(root, forged, authorized=True)
    # The adapter checks it too, whoever calls it.
    with pytest.raises(Failure, match="Nothing was sent"):
        claude_plan.analyze(
            claude_plan.Options(OPUS), {}, "", {}, 5, runtime.RunDiagnostics()
        )
    command = Path(sys.executable).parent / "knowquarry"
    result = subprocess.run(
        [command, "--workspace", root, "analyze", ids[0], "--provider", "claude-plan"]
        + ["--allow-remote", "--model", OPUS],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2 and "can't use your Claude plan yet" in result.stderr
    assert fake.calls == [] and not list(root.glob("analyses/*"))


def test_no_setting_or_variable_opens_the_gate():
    source = Path(claude_plan.__file__).read_text()
    assert source.count("UNAVAILABLE = ") == 1
    for path in Path(claude_plan.__file__).parent.glob("*.py"):
        assert "UNAVAILABLE = None" not in path.read_text() or path.name == "codex.py"


# Sign-in


@pytest.mark.parametrize(
    ("changes", "login"),
    [
        ({}, "pro"),
        ({"auth": signed_in("max")}, "max"),
        ({"auth": signed_in("team")}, "other_plan"),
        ({"auth": signed_in(None)}, "unknown"),
        ({"auth": signed_in(7)}, "other_plan"),
        ({"auth": signed_in(authMethod="api_key")}, "api"),
        ({"auth": signed_in(authMethod="api_key_helper")}, "api"),
        ({"auth": signed_in(authMethod="oauth_token")}, "api"),
        ({"auth": signed_in(authMethod="third_party", apiProvider="bedrock")}, "api"),
        ({"auth": signed_in(apiProvider="vertex")}, "api"),
        ({"auth": signed_in(apiProvider=None)}, "unknown"),
        ({"auth": signed_in(authMethod=None)}, "unknown"),
        ({"auth": signed_in(loggedIn="yes")}, "unknown"),
        ({"auth": SIGNED_OUT}, "signed_out"),
        ({"raw_status": "Signed in with Claude Pro"}, "unknown"),
        ({"raw_status": "[]"}, "unknown"),
    ],
)
def test_only_a_confirmed_plan_can_send(fake, gate_open, library, changes, login):
    root, ids = library
    fake.set(**changes)
    found = claude_plan.detect()
    ready = login in ("pro", "max")
    assert found["login"] == login
    assert engines.readiness("claude-plan", found).ready is ready
    assert not any(word in json.dumps(found) for word in PRIVATE)
    if ready:
        analyze(root, ids[0])
        assert len(fake.sent) == 1
    else:
        with pytest.raises(Failure) as caught:
            analyze(root, ids[0])
        assert caught.value.code == ErrorCode.AUTH_MISMATCH
        assert fake.sent == []


def test_an_old_or_missing_cli_cannot_send(fake, gate_open, library):
    root, ids = library
    fake.set(version="2.1.284 (Claude Code)")
    assert "claude update" in str(engines.detect("claude-plan"))
    with pytest.raises(Failure) as caught:
        analyze(root, ids[0])
    assert caught.value.code == ErrorCode.RUNTIME_OUTDATED and fake.sent == []
    fake.path.unlink()
    assert "isn't installed" in str(engines.detect("claude-plan"))
    with pytest.raises(Failure) as caught:
        analyze(root, ids[0])
    assert caught.value.code == ErrorCode.EXECUTABLE_MISSING


def test_api_billing_settings_never_reach_claude_code(
    fake, gate_open, library, monkeypatch
):
    root, ids = library
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_PROFILE",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_SIMPLE",
        "CI",
    ):
        monkeypatch.setenv(name, SECRET)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/chosen/by/user")
    state = engines.detect("claude-plan")
    assert state.ready and "API key in your environment is not used" in state.detail
    analyze(root, ids[0])
    (sent,) = fake.sent
    for call in fake.calls:
        assert SECRET not in json.dumps(call)
        assert call["env"]["CLAUDE_CONFIG_DIR"] == "/chosen/by/user"
        assert set(call["env"]) <= {
            *("HOME", "TMPDIR", "PATH", "NO_COLOR", "USER", "LOGNAME"),
            *("CLAUDE_CONFIG_DIR", "DISABLE_AUTOUPDATER"),
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
            *claude_plan.CONTROLS,
            *(
                "LC_CTYPE",
                "__CF_USER_TEXT_ENCODING",
                "PWD",
                "SHLVL",
                "_",
            ),  # Python, OS.
        }
    assert sent["env"]["HOME"] == str(Path.home())
    assert sent["files"] == [] and sent["cwd"] != os.getcwd()


# The request and its result


def test_the_request_is_isolated_and_recorded_without_costs(fake, gate_open, library):
    root, ids = library
    result = analyze(root, ids[0])
    assert result.runtime == "claude-plan"
    (sent,) = fake.sent
    args = sent["args"]
    for flag, value in {
        "--model": OPUS,
        "--effort": "medium",
        "--setting-sources": "",
        "--tools": "",
        "--max-turns": "1",
    }.items():
        assert args[args.index(flag) + 1] == value
    assert {"--restricted", "--safe-mode", "--no-session-persistence"} <= set(args)
    # Bare mode can't use a plan, and a budget belongs to API billing.
    assert not {"--bare", "--max-budget-usd", "--fallback-model"} & set(args)
    run = record(root)
    assert (run["state"], run["auth_mode"], run["billing"]) == (
        *("published", "claude-plan", "claude_plan"),
    )
    assert run["telemetry"]["total_cost_usd"] is None
    assert run["telemetry"]["model_usage"][OPUS]["costUSD"] is None
    assert run["telemetry"]["usage"]["input_tokens"] == 100
    analyze(root, ids[0])  # Reused, not sent again.
    assert len(fake.sent) == 1
    (note,) = services.recent_notes(root)
    assert note.runtime == "claude-plan"


@pytest.mark.parametrize(
    ("problem", "code"),
    [
        (LIMIT, ErrorCode.QUOTA_EXHAUSTED),
        ({"result": "You've hit your weekly limit"}, ErrorCode.QUOTA_EXHAUSTED),
        ({"result": "Not logged in · Please run /login"}, ErrorCode.AUTH_REJECTED),
        ({"api_error_status": 401, "result": "x"}, ErrorCode.AUTH_REJECTED),
        ({"api_error_status": 404, "result": "x"}, ErrorCode.PROVIDER_ERROR),
        ({"api_error_status": 529, "result": "x"}, ErrorCode.PROVIDER_ERROR),
    ],
)
def test_a_failure_is_sent_once_and_never_elsewhere(
    fake, gate_open, library, problem, code
):
    root, ids = library
    fake.set(problems=[problem])
    with pytest.raises(Failure) as caught:
        analyze(root, ids[0])
    assert caught.value.code == code and len(fake.sent) == 1
    run = record(root)
    assert run["state"] == code and run["telemetry"]["total_cost_usd"] is None
    kept = "".join(p.read_text() for p in root.glob(".knowquarry/**/*") if p.is_file())
    assert "[EMAIL]" in kept and not any(word in kept for word in PRIVATE)
    assert not list(root.glob("analyses/**/learning-notes.md"))


@pytest.mark.parametrize(
    "changes",
    [
        {"model": "opus"},
        {"model": "claude-fable-5-2"},
        {"model": "claude-opus-5-5", "reasoning_effort": "minimal"},
        {"max_budget_usd": 1.0},
    ],
)
def test_unsupported_settings_are_refused_not_replaced(
    fake, gate_open, library, changes
):
    root, ids = library
    with pytest.raises(Failure) as caught:
        analyze(root, ids[0], **changes)
    assert caught.value.code == ErrorCode.INVALID_OPTIONS and fake.calls == []


def test_a_batch_stops_at_a_limit_and_continues_after_review(fake, gate_open, library):
    root, ids = library
    fake.set(problems=[None, LIMIT])
    done = batch.run(root, batch.review(root, ids, SETTINGS), authorized=True)
    assert (done.state, done.code) == ("paused", "quota_exhausted")
    assert len(fake.sent) == 2  # The third was not tried.
    saved = batch.saved(root).batch
    assert saved.settings == SETTINGS
    again = batch.review_again(root, saved, retry=True)
    done = batch.run(root, again, authorized=True)
    assert done.state == "completed" and len(fake.sent) == 4
    # A paused batch can't continue once the sign-in changes to an API key.
    fake.set(auth=signed_in(authMethod="api_key"))
    other = replace(SETTINGS, reasoning_effort="high")
    done = batch.run(root, batch.review(root, ids, other), authorized=True)
    assert (done.state, done.code) == ("paused", ErrorCode.AUTH_MISMATCH)
    assert len(fake.sent) == 4


def test_old_settings_never_become_plan_requests(fake, gate_open, library):
    """With the gate open and a plan signed in, the API-key mode still can't run."""
    root, ids = library
    old = replace(SETTINGS, provider="claude-code", max_budget_usd=0.1)
    with pytest.raises(Failure, match="no longer runs Claude Code with an API key"):
        services.analyze_source(root, old.request(ids[0]))
    with pytest.raises(Failure, match="no longer runs"):
        batch.review(root, ids, old)
    assert not engines.detect("claude-code").ready
    assert fake.calls == []


# Screens


def app_with(tmp_path, root, **settings):
    """The real checks against the fake CLI. Codex is not installed."""
    location = tmp_path / "config.toml"
    cfg = config.Config(workspace=root, **settings)
    config.save(cfg, location)
    real, _ = probes()
    real = replace(
        real,
        checks=services.environment_checks,
        efforts=engines.model_efforts,
        readiness=engines.detect,
    )
    return KnowQuarryApp(config_path=location, probes=real), cfg, location


def test_setup_signs_in_and_uses_the_recommended_settings(
    fake, gate_open, library, tmp_path
):
    root, _ = library
    fake.set(auth=SIGNED_OUT)
    app, _, location = app_with(tmp_path, root)
    app.start = "setup"
    asked = []

    def sign_in(_app, key):
        asked.append(key)
        fake.set(auth=signed_in())

    app.probes = replace(app.probes, sign_in=sign_in)

    async def steps(app, pilot):
        await fill(tmp_path)(app, pilot)
        app.screen.query_one("#engine-claude-plan", RadioButton).value = True
        await pilot.pause()
        assert "isn't signed in" in text(app, "#engine-status")
        button = app.screen.query_one("#sign-in", Button)
        assert button.display and "claude auth login" in str(button.label)
        button.press()
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert pressed(app) == "claude-plan" and not button.display
        assert "Claude Pro plan" in text(app, "#engine-status")
        await pilot.click("#next")
        await pilot.pause(0.25)
        await app.workers.wait_for_complete()
        assert app.screen.query_one("#model-choice", Select).value == OPUS
        assert app.screen.query_one("#model-effort", Select).display
        await finish(app, pilot)

    asyncio.run(drive(app, steps))
    saved = config.load(location)
    assert (saved.runtime, saved.model, saved.reasoning_effort) == (
        *("claude-plan", OPUS, None),
    )
    assert asked == ["claude-plan"] and fake.sent == []


def test_single_and_batch_reviews_agree(fake, gate_open, library, tmp_path):
    root, ids = library
    app, cfg, _ = app_with(tmp_path, root, runtime="claude-plan", model=OPUS)

    async def steps(app, pilot):
        (source,) = [s for s in services.list_sources(root) if s.source_id == ids[0]]
        one = await opened(app, pilot, ConfirmAnalysis(source, cfg))
        shown = text(app, "#consent-details")
        for words in ("Claude plan login", OPUS, "not API-key billing", "credits"):
            assert words in shown
        app.screen.query_one("#consent-send", Button).press()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, ids[:1]))
        reviewed = app.screen.reviewed.settings
        assert one[0] == reviewed.request(ids[0])
        assert reviewed.reasoning_effort == "medium"
        details = text(app, "#review-details")
        assert "Claude plan login" in details and "not API-key billing" in details
        assert not app.screen.query_one("#review-send", Button).disabled

    asyncio.run(drive(app, steps))
    assert fake.sent == []


def test_screens_cannot_send_while_the_gate_is_closed(fake, library, tmp_path):
    root, ids = library
    app, cfg, _ = app_with(tmp_path, root, runtime="claude-plan", model=OPUS)

    async def steps(app, pilot):
        assert "can't use your Claude plan yet" in text(app, "#health")
        source = services.list_sources(root)[0]
        await opened(app, pilot, ConfirmAnalysis(source, cfg))
        assert "can't use your Claude plan yet" in text(app, "#consent-status")
        assert app.screen.query_one("#consent-send", Button).disabled
        app.screen.action_cancel()
        await pilot.pause()
        await opened(app, pilot, ReviewBatch(cfg, ids))
        assert app.screen.query_one("#review-send", Button).disabled

    asyncio.run(drive(app, steps))
    assert fake.sent == []


def test_the_real_sign_in_command_is_the_official_one():
    command = engines.ENGINES["claude-plan"].sign_in_command
    assert command == ("claude", "auth", "login", "--claudeai")
