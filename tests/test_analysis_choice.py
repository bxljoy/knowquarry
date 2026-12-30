"""Choosing engine, model, effort and batch policy on a review, with two fake CLIs."""

import asyncio
import json
import os
from dataclasses import replace

import pytest
from fake_claude import SIGNED_OUT, FakeClaude
from legacy import preview
from test_batch import bench, states  # noqa: F401
from test_batch_ui import press, until
from test_engines import opened
from test_ui import drive, probes, text
from textual.widgets import Button, Input, Select

from knowquarry import batch, config, engines, search, services
from knowquarry.analysis_ui import AnalysisChoice
from knowquarry.batch import Policy
from knowquarry.batch_ui import BatchScreen, ReviewBatch
from knowquarry.library_ui import ConfirmAnalysis, LibraryScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.runtime import ErrorCode
from knowquarry.ui import KnowQuarryApp

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
LEVELS = ("low", "medium", "high")
CODEX = batch.Settings("codex", "codex-test", "medium", "general", "source", 600)
CLAUDE = replace(CODEX, provider="claude-plan", model=OPUS)
SAVED = {
    "codex": {"runtime": "codex", "model": "codex-test"},
    "claude-plan": {"runtime": "claude-plan", "model": OPUS},
}


@pytest.fixture
def both(bench, tmp_path, monkeypatch):  # noqa: F811
    """Fake Codex and fake Claude Code, both signed in. Nothing real is on PATH."""
    claude = FakeClaude(tmp_path / "claude-bin")
    monkeypatch.setenv("PATH", f"{os.environ['PATH']}{os.pathsep}{claude.folder}")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    bench.claude = claude
    bench.sent = lambda: (len(bench.calls), len(claude.sent))
    return bench


@pytest.fixture
def make(both, tmp_path):
    def build(**settings):
        location = tmp_path / "config.toml"
        cfg = config.Config(workspace=both.root, **settings)
        config.save(cfg, location, replace_existing=True)
        fake, _ = probes()
        fake = replace(
            fake,
            models=lambda engine="codex": (
                ["codex-test", "codex-other"] if engine == "codex" else None
            ),
            efforts=lambda key, _model: LEVELS if key == "codex" else ("low", "medium"),
            readiness=engines.detect,
        )
        return KnowQuarryApp(config_path=location, probes=fake), cfg

    return build


def play(app, steps, size=(100, 40)):
    asyncio.run(drive(app, steps, size=size))


def picker(app, name):
    return app.screen.query_one(f"#analysis-{name}", Select)


def shown(app, name):
    return app.screen.query_one(f"#analysis-{name}-row").display


async def pick(app, pilot, name, value):
    target = "#review-policy" if name == "policy" else f"#analysis-{name}"
    app.screen.query_one(target, Select).value = value
    await settled(app, pilot)


async def settled(app, pilot):
    for _ in range(3):  # A choice is checked first, and then reviewed.
        await pilot.pause()
        await app.workers.wait_for_complete()
    await pilot.pause()


async def open_single(app, pilot, row=0):
    app.screen.action_library()
    await pilot.pause()
    app.screen.query_one("#sources").move_cursor(row=row)
    await pilot.pause()
    await press(app, pilot, "#library-analyze")
    await settled(app, pilot)
    assert isinstance(app.screen, ConfirmAnalysis)


@pytest.mark.parametrize(
    ("saved", "other", "names"),
    [
        ("codex", "claude-plan", ("Anthropic", "Claude plan login", "usage credits")),
        ("claude-plan", "codex", ("OpenAI", "ChatGPT login", "ChatGPT credits")),
    ],
)
def test_one_analysis_with_the_other_engine(both, make, saved, other, names):
    both.add("a", "b")
    app, _ = make(**SAVED[saved], reasoning_effort="low")
    before = app.config_path.read_bytes()

    async def steps(app, pilot):
        await open_single(app, pilot)
        assert (picker(app, "engine").value, picker(app, "model").value) == (
            saved,
            SAVED[saved]["model"],
        )
        assert picker(app, "effort").value == "low"
        await pick(app, pilot, "engine", other)
        # Nothing carries over from the saved engine.
        model = OPUS if other == "claude-plan" else ""
        assert picker(app, "model").value == model
        await pick(app, pilot, "model", SAVED[other]["model"])
        assert picker(app, "effort").value == "medium"
        details = text(app, "#consent-details")
        for words in (*names, SAVED[other]["model"], "Requested effort: Medium"):
            assert words in details
        assert both.sent() == (0, 0)
        assert not (both.root / ".knowquarry").exists()
        await press(app, pilot, "#consent-send")
        await settled(app, pilot)
        assert isinstance(app.screen, LibraryScreen)
        assert "note ready" in text(app, "#library-status") or "Partial" in text(
            app, "#library-status"
        )
        assert both.sent() == ((1, 0) if other == "codex" else (0, 1))

        # The next review starts from the saved settings again.
        app.screen.query_one("#sources").move_cursor(row=1)
        await press(app, pilot, "#library-analyze")
        await settled(app, pilot)
        assert picker(app, "engine").value == saved
        assert picker(app, "model").value == SAVED[saved]["model"]
        assert picker(app, "effort").value == "low"
        await pick(app, pilot, "engine", other)
        await press(app, pilot, "#consent-cancel")
        assert "No transcript was sent" in text(app, "#library-status")
        assert app.config.runtime == saved

    play(app, steps)
    assert sum(both.sent()) == 1
    assert app.config_path.read_bytes() == before


def test_going_back_to_the_saved_engine_restores_its_settings(both, make):
    (sid,) = both.add("a")
    app, cfg = make(**SAVED["codex"], reasoning_effort="high")

    async def steps(app, pilot):
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        await settled(app, pilot)
        await pick(app, pilot, "engine", "claude-plan")
        await pick(app, pilot, "model", SONNET)
        assert app.screen.reviewed.settings == replace(CLAUDE, model=SONNET)
        await pick(app, pilot, "engine", "codex")
        assert app.screen.reviewed.settings == replace(CODEX, reasoning_effort="high")

    play(app, steps)


def test_choices_that_cannot_be_used_are_never_sent(both, make):
    (sid,) = both.add("a")
    app, cfg = make(**SAVED["claude-plan"])

    async def steps(app, pilot):
        for screen, send in (
            (ConfirmAnalysis(services.list_sources(both.root)[0], cfg), "#consent"),
            (ReviewBatch(cfg, [sid]), "#review"),
        ):
            result = await opened(app, pilot, screen)
            await settled(app, pilot)
            button = app.screen.query_one(f"{send}-send", Button)
            assert not button.disabled
            await pick(app, pilot, "model", engines.MODEL_CUSTOM)
            custom = app.screen.query_one("#analysis-custom", Input)
            assert custom.display and button.disabled and not shown(app, "effort")
            for name, reason in (
                ("", "Enter a model"),
                ("opus", "exact Claude model"),
                ("claude-fable-5-2", "usage credits"),
                ("bad name", "valid model identifier"),
            ):
                custom.value = name
                await settled(app, pilot)
                assert reason in text(app, f"{send}-status"), name
                assert button.disabled
                screen.confirm()
                assert not result
            custom.value = "claude-opus-5-1"
            await settled(app, pilot)
            assert not button.disabled
            # The effort of an unlisted model is left to the provider.
            assert screen.reviewed.settings.reasoning_effort is None
            # A press that arrives before a change is checked sends nothing.
            picker(app, "model").value = SONNET
            screen.confirm()
            await settled(app, pilot)
            assert app.screen is screen and not result
            await pilot.press("escape")

    play(app, steps)
    assert both.sent() == (0, 0)


def test_an_engine_that_is_not_ready_says_why(both, make):
    (sid,) = both.add("a")
    both.claude.set(auth=SIGNED_OUT)
    app, cfg = make(**SAVED["codex"])

    async def steps(app, pilot):
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        await settled(app, pilot)
        await pick(app, pilot, "engine", "claude-plan")
        status = text(app, "#review-status")
        assert "isn't signed in" in status and "claude auth login" in status
        assert app.screen.query_one("#review-send", Button).disabled
        # It is never replaced by the engine that is ready.
        assert picker(app, "engine").value == "claude-plan"
        both.claude.set(auth=both.claude.state["after_login"])
        await pick(app, pilot, "engine", "codex")
        await pick(app, pilot, "engine", "claude-plan")
        assert not app.screen.query_one("#review-send", Button).disabled
        await pilot.press("escape")
        (source,) = services.list_sources(both.root)
        (both.base / "bin" / "codex").unlink()
        await opened(app, pilot, ConfirmAnalysis(source, cfg))
        await settled(app, pilot)
        assert "Codex isn't installed" in text(app, "#consent-status")
        assert app.screen.query_one("#consent-send", Button).disabled

    play(app, steps)
    assert both.sent() == (0, 0)


def test_a_retired_saved_engine_can_be_left_for_one_analysis(both, make):
    (sid,) = both.add("a")
    app, cfg = make(runtime="claude-code", model=OPUS)

    async def steps(app, pilot):
        await opened(app, pilot, ReviewBatch(cfg, [sid]))
        await settled(app, pilot)
        assert "no longer runs" in text(app, "#review-status")
        assert not shown(app, "model") and not shown(app, "effort")
        await pick(app, pilot, "engine", "codex")
        assert shown(app, "model")
        assert len(app.screen.reviewed.send) == 1

    play(app, steps)


def test_a_single_analysis_opens_the_matching_note_instead_of_sending(both, make):
    (sid,) = both.add("a")
    services.analyze_source(both.root, CODEX.request(sid))
    app, _ = make(**SAVED["codex"])

    async def steps(app, pilot):
        await open_single(app, pilot)
        button = app.screen.query_one("#consent-send", Button)
        assert str(button.label) == "Open existing note"
        assert "Nothing will be sent" in text(app, "#consent-details")
        await pick(app, pilot, "engine", "claude-plan")
        assert str(button.label) == "Send transcript"
        assert "note made with other settings" in text(app, "#consent-details")
        await pick(app, pilot, "engine", "codex")
        await press(app, pilot, "#consent-send")
        await settled(app, pilot)
        assert isinstance(app.screen, NoteReader)

    play(app, steps)
    assert both.sent() == (1, 0)


def outcomes(reviewed):
    return [item.outcome for item in reviewed.items]


def test_default_policy_sends_only_transcripts_without_any_note(both):
    ids = both.add("a", "b", "c", "d")
    for sid, made in zip(ids, (CODEX, CLAUDE, replace(CLAUDE, output_language="de"))):
        services.analyze_source(both.root, made.request(sid))
    before, sent = both.snapshot("analyses", "sources"), both.sent()
    for settings, same in ((CODEX, 0), (CLAUDE, 1)):
        expected = ["has_note"] * 3 + ["send"]
        expected[same] = "cached"
        assert outcomes(batch.review(both.root, ids, settings)) == expected
        current = batch.review(both.root, ids, settings, Policy.CURRENT)
        expected = ["send"] * 4
        expected[same] = "cached"
        assert outcomes(current) == expected
        assert [i.noted for i in current.items] == [True] * 3 + [False]
    assert both.snapshot("analyses", "sources") == before and both.sent() == sent

    result = both.run(batch.review(both.root, ids, CLAUDE))
    assert states(result) == ["skipped", "cached", "skipped", "completed"]
    assert both.sent() == (sent[0], sent[1] + 1)
    # On purpose: new notes beside the old ones, which stay as they are.
    result = both.run(batch.review(both.root, ids, CODEX, Policy.CURRENT))
    assert states(result) == ["cached"] + ["completed"] * 3
    assert before.items() <= both.snapshot("analyses", "sources").items()
    assert not batch.review(both.root, ids, CODEX, Policy.CURRENT).send


def test_the_review_changes_with_policy_and_settings(both, make):
    ids = both.add("a", "b", "c")
    for sid in ids[:2]:
        services.analyze_source(both.root, CLAUDE.request(sid))
    services.analyze_source(both.root, CODEX.request(ids[2]))
    app, cfg = make(**SAVED["claude-plan"])

    async def steps(app, pilot):
        app.push_screen(ReviewBatch(cfg, ids), lambda found: confirmed.append(found))
        await settled(app, pilot)
        button = app.screen.query_one("#review-send", Button)
        details = text(app, "#review-details")
        assert "matching note, not sent (2)" in details
        assert "made with other settings, not sent (1)" in details
        assert all(f"Title {name}" in details for name in "abc")
        assert button.disabled and "Nothing needs to be sent" in text(
            app, "#review-status"
        )
        app.screen.confirm()
        await pick(app, pilot, "policy", Policy.CURRENT)
        assert str(button.label) == "Send 1 transcript" and not button.disabled
        assert "Title c — has a note made with other" in text(app, "#review-details")
        await pick(app, pilot, "engine", "codex")
        await pick(app, pilot, "model", "codex-test")
        assert str(button.label) == "Send 2 transcripts"
        await pick(app, pilot, "effort", "high")
        assert str(button.label) == "Send 3 transcripts"
        app.screen.query_one("#review-policy", Select).value = Policy.MISSING
        app.screen.confirm()  # Before the new policy was reviewed.
        await settled(app, pilot)
        assert button.disabled and isinstance(app.screen, ReviewBatch)

    confirmed = []
    play(app, steps)
    assert not confirmed and both.sent() == (1, 2) and not both.files()


def test_only_valid_notes_of_the_same_transcript_count(both):
    ids = both.add("a", "b", "c", "d", "e")
    for sid in ids[:3]:
        services.analyze_source(both.root, CODEX.request(sid))
    preview(both.root, ids[3])

    def note(sid):
        (folder,) = (both.root / "analyses" / sid[6:]).iterdir()
        return folder

    def rewrite(path, data):
        path.chmod(0o600)
        path.write_bytes(data)

    rewrite(note(ids[0]) / "analysis.json", b"{}")  # Damaged.
    (note(ids[1]) / "validation.json").unlink()  # Incomplete.
    # A complete bundle that belongs to another transcript.
    target = both.root / "analyses" / ids[4][6:]
    target.mkdir()
    moved = note(ids[2])
    os.symlink(moved, target / moved.name)
    found = batch.review(both.root, ids, CLAUDE)
    assert outcomes(found) == ["send", "send", "has_note", "send", "send"]
    (target / moved.name).unlink()
    (target / moved.name).mkdir()
    for path in moved.iterdir():
        (target / moved.name / path.name).write_bytes(path.read_bytes())
    assert outcomes(batch.review(both.root, ids[4:], CLAUDE)) == ["send"]


def test_same_titles_and_oversized_transcripts(both):
    names = ("one.txt", "two.txt")
    ids = []
    for name, language in zip(names, ("en", "de")):
        path = both.base / name
        path.write_text(f"Text in {language}")
        ids.append(
            services.import_file(
                both.root, services.ImportRequest(path, "Same", language=language)
            )
        )
    path.write_text("word " * 110_000)
    ids.append(services.import_file(both.root, services.ImportRequest(path, "Same")))
    services.analyze_source(both.root, CODEX.request(ids[0]))
    for policy in Policy:
        found = batch.review(both.root, ids, CODEX, policy)
        assert outcomes(found) == ["cached", "send", "excluded"]
        assert found.items[2].code == "too_large"


def test_a_note_made_after_the_review_reduces_the_work(both):
    ids = both.add("a", "b")
    reviewed = batch.review(both.root, ids, CLAUDE)
    services.analyze_source(both.root, CODEX.request(ids[0]))
    result = both.run(reviewed)
    assert states(result) == ["skipped", "completed"]
    assert "other settings" in result.items[0].reason and both.sent() == (1, 1)


def test_continuing_never_adds_transcripts_to_the_batch(both):
    ids = both.add("a", "b", "c", "d")
    services.analyze_source(both.root, CODEX.request(ids[0]))
    both.claude.set(problems=[{"api_error_status": 429, "result": "session limit"}])
    paused = both.run(batch.review(both.root, ids, CLAUDE))
    assert states(paused) == ["skipped", "failed", "pending", "pending"]
    assert paused.code == ErrorCode.QUOTA_EXHAUSTED and both.sent() == (1, 1)
    (file,) = both.files()
    (confirmed,) = json.loads(file.read_text())["confirmations"]
    assert confirmed["sources"] == ids[1:] and confirmed["policy"] == "missing"

    # The note that kept the first one out disappears. Another one gets a note.
    (both.root / "analyses" / ids[0][6:]).rename(both.base / "gone")
    services.analyze_source(both.root, CODEX.request(ids[2]))
    again = both.again(retry=True)
    assert [i.source_id for i in again.items] == ids[1:]
    assert outcomes(again) == ["send", "has_note", "send"]
    assert again.settings == CLAUDE
    result = both.run(again)
    assert states(result) == ["skipped", "completed", "skipped", "completed"]
    assert both.sent() == (2, 3)


def test_a_batch_saved_by_an_earlier_version_continues_as_before(both):
    ids = both.add("a", "b")
    services.analyze_source(both.root, CLAUDE.request(ids[1]))
    both.plan(a="quota")
    both.run(batch.review(both.root, ids, CODEX, Policy.CURRENT))
    (file,) = both.files()
    data = json.loads(file.read_text())
    del data["confirmations"][0]["policy"]
    file.write_text(json.dumps(data))
    saved = both.saved()
    assert saved.policy is Policy.CURRENT
    # It compared exact settings, so the other engine's note doesn't stop it.
    assert outcomes(both.again()) == ["send"]


def test_a_batch_with_the_other_engine_is_frozen(both, make):
    both.add("a", "b")
    both.claude.set(problems=[{"api_error_status": 429, "result": "session limit"}])
    app, cfg = make(**SAVED["codex"])
    before = app.config_path.read_bytes()

    async def steps(app, pilot):
        ids = [s.source_id for s in services.list_sources(both.root)]

        def start(found):
            app.start_batch(both.root, found)
            app.push_screen(BatchScreen(app.config))

        app.push_screen(ReviewBatch(cfg, ids), start)
        await settled(app, pilot)
        await pick(app, pilot, "engine", "claude-plan")
        await press(app, pilot, "#review-send")
        await until(pilot, lambda: not app.batch_running)
        assert "Paused" in text(app, "#batch-summary")
        assert both.sent() == (0, 1)  # It stopped, and Codex was not tried.
        await press(app, pilot, "#batch-continue")
        await until(pilot, lambda: app.screen.reviewed is not None)
        assert not app.screen.query(AnalysisChoice)
        assert not app.screen.query("#review-policy")
        details = text(app, "#review-details")
        assert "Anthropic via Claude Code" in details and OPUS in details
        await press(app, pilot, "#review-send")
        await until(pilot, lambda: not app.batch_running)

    play(app, steps)
    assert both.sent() == (0, 2) and app.config_path.read_bytes() == before


def test_notes_of_both_engines_stay_readable_and_searchable(both):
    (sid,) = both.add("a")
    notes = [
        services.analyze_source(both.root, made.request(sid)).path
        for made in (CODEX, CLAUDE)
    ]
    assert notes[0] != notes[1]
    runtimes = {n.runtime for n in services.source_notes(both.root, sid)}
    assert runtimes == {"codex", "claude-plan"}
    index = search.Index(both.root)
    assert index.search("notes", "demo").hits  # The newest one.
    index.close()


def test_reviews_work_with_the_keyboard_in_a_small_terminal(both, make):
    (sid,) = both.add("a")
    app, cfg = make(**SAVED["codex"])

    async def steps(app, pilot):
        (source,) = services.list_sources(both.root)
        for screen, rows in (
            (ConfirmAnalysis(source, cfg), ("engine", "model", "effort")),
            (ReviewBatch(cfg, [sid]), ("engine", "model", "effort")),
        ):
            await opened(app, pilot, screen)
            await settled(app, pilot)
            assert app.focused.id.endswith("-cancel")
            buttons = [one for one in app.screen.query(Button) if one.display]
            regions = [picker(app, name).region for name in rows]
            regions += [button.region for button in buttons]
            for region in regions:
                assert region.width >= 10 and region.height
                assert region.right <= 60 and region.bottom <= 20, region
            while app.focused.id != "analysis-engine":
                await pilot.press("shift+tab")
            await pilot.press("enter", "down", "enter")
            await settled(app, pilot)
            assert picker(app, "engine").value == "claude-plan"
            assert screen.reviewed.settings == CLAUDE
            await pilot.press("escape")
            assert app.screen is not screen

    play(app, steps, size=(60, 20))
    assert both.sent() == (0, 0)
