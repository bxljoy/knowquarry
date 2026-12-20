"""Headless tests of the batch screens, with a fake provider CLI held at will."""

import asyncio
import time

import pytest
from test_batch import bench  # noqa: F401
from test_ui import drive, probes, text
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Input,
    OptionList,
    Select,
)

from knowquarry import batch, config, services
from knowquarry.batch_ui import Ask, BatchScreen, ChooseBatch, ReviewBatch
from knowquarry.library_ui import LibraryMenu, LibraryScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.search_ui import SearchScreen
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import DashboardScreen, KnowQuarryApp, SetupScreen


@pytest.fixture
def make(bench, tmp_path):  # noqa: F811
    def build(**settings):
        location = tmp_path / "config.toml"
        values = {"runtime": "codex", "model": "codex-test"} | settings
        config.save(
            config.Config(workspace=bench.root, **values),
            location,
            replace_existing=True,
        )
        fake, _ = probes()
        return KnowQuarryApp(config_path=location, probes=fake)

    return build


def play(app, steps, size=(100, 34)):
    asyncio.run(drive(app, steps, size=size))


async def until(pilot, condition):
    """Wait for something a running batch does in the background."""
    limit = time.monotonic() + 15
    while not condition():
        assert time.monotonic() < limit, "timed out"
        await pilot.pause(0.02)
    await pilot.pause()


async def press(app, pilot, selector):
    app.screen.query_one(selector, Button).press()
    await pilot.pause()


def enabled(app, selector):
    button = app.screen.query_one(selector, Button)
    return button.display and not button.disabled


async def choose(app, pilot, *indexes):
    """From the Dashboard to the review of the chosen rows."""
    app.screen.action_library()
    await pilot.pause()
    app.screen.more_actions()
    await pilot.pause()
    assert isinstance(app.screen, LibraryMenu)
    await press(app, pilot, "#library-batch")
    assert isinstance(app.screen, ChooseBatch)
    listing = app.screen.query_one("#choose-list", OptionList)
    for index in indexes:
        listing.highlighted = index
        listing.action_select()
        await pilot.pause()
    await press(app, pilot, "#choose-review")
    await until(pilot, lambda: app.screen.reviewed is not None)


def shown_states(app):
    table = app.screen.query_one(DataTable)
    return [str(table.get_row_at(i)[0]) for i in range(table.row_count)]


def test_choose_review_confirm_and_read(bench, make):  # noqa: F811
    bench.add("a", "b", "c")
    app = make()

    async def steps(app, pilot):
        await choose(app, pilot, 0, 2)
        details = text(app, "#review-details")
        assert "Will be sent (2)" in details and "Title a" in details
        assert "Title b" not in details
        assert "OpenAI via Codex" in details and "codex-test" in details
        assert "not API-key billing" in details
        assert bench.calls == [] and not bench.files()
        button = app.screen.query_one("#review-send", Button)
        assert str(button.label) == "Send 2 transcripts"
        assert app.focused.id == "review-cancel"
        await press(app, pilot, "#review-send")
        assert isinstance(app.screen, BatchScreen)
        await until(pilot, lambda: not app.batch_running)
        assert bench.calls == ["a", "c"]
        assert shown_states(app) == ["Completed", "Completed"]
        summary = text(app, "#batch-summary")
        assert "Batch finished." in summary and "2 completed · 0 remaining" in summary
        assert "Elapsed" in summary
        await press(app, pilot, "#batch-open")
        assert isinstance(app.screen, NoteReader)
        await until(pilot, lambda: not app.screen.query_one("#reader-status").display)
        await pilot.press("escape")
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen)
        assert sum(s.note is not None for s in app.screen.sources) == 2

    play(app, steps)


def test_cancelling_the_review_sends_nothing(bench, make):  # noqa: F811
    bench.add("a")
    app = make()

    async def steps(app, pilot):
        await choose(app, pilot, 0)
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen)
        assert not app.batch_running and bench.calls == [] and not bench.files()

    play(app, steps)


def test_selection_filters_and_limit(bench, make):  # noqa: F811
    ids = bench.add(*(f"t{i:02}" for i in range(23)))
    services.analyze_source(bench.root, bench.settings.request(ids[0]))
    app = make()

    async def steps(app, pilot):
        app.push_screen(ChooseBatch(batch.candidates(bench.root)))
        await pilot.pause()
        listing = app.screen.query_one("#choose-list", OptionList)
        assert listing.option_count == 22  # Analyzed ones are hidden at first.
        assert not enabled(app, "#choose-review")
        await press(app, pilot, "#choose-visible")
        assert len(app.screen.selected) == 20
        assert "2 left out" in text(app, "#choose-count")
        listing.highlighted = 21
        listing.action_select()
        await pilot.pause()
        assert len(app.screen.selected) == 20
        assert "at most 20" in text(app, "#choose-count")
        app.screen.query_one("#choose-show", Select).value = ""
        await pilot.pause()
        assert listing.option_count == 23
        assert "has a note" in str(listing.get_option_at_index(0).prompt)
        assert len(app.screen.selected) == 20
        await press(app, pilot, "#choose-clear")
        assert not app.screen.selected

    play(app, steps)


def test_channel_filter_keeps_hidden_choices_visible_in_the_count(make):
    app = make()
    found = [
        batch.Candidate(
            services.Source(f"local:{i:064x}", f"Talk {i}", "en", "manual", None),
            channel,
            False,
        )
        for i, channel in enumerate(("Alpha", "Beta [x]", None))
    ]

    async def steps(app, pilot):
        app.push_screen(ChooseBatch(found))
        await pilot.pause()
        await press(app, pilot, "#choose-visible")
        app.screen.query_one("#choose-channel", Select).value = "Beta [x]"
        await pilot.pause()
        assert app.screen.query_one("#choose-list", OptionList).option_count == 1
        assert "3 of at most 20 selected · 2 hidden" in text(app, "#choose-count")

    play(app, steps)


def test_claude_needs_a_budget_and_shows_the_total(bench, make):  # noqa: F811
    bench.add("a", "b")
    app = make(runtime="claude-code", model="claude-test")

    async def steps(app, pilot):
        app.push_screen(
            ReviewBatch(
                app.config, [s.source_id for s in services.list_sources(bench.root)]
            )
        )
        await pilot.pause()
        await until(pilot, lambda: "budget" in text(app, "#review-status"))
        assert not enabled(app, "#review-send")
        cost = app.screen.query_one("#review-cost", Input)
        for wrong in ("0", "-1", "nan", "x"):
            cost.value = wrong
            await pilot.pause()
            assert not enabled(app, "#review-send")
        cost.value = "1.5"
        await until(pilot, lambda: enabled(app, "#review-send"))
        details = text(app, "#review-details")
        assert "$1.50 each, $3.00 in total" in details and "Anthropic" in details
        cost.value = ""
        await pilot.pause()
        assert not enabled(app, "#review-send") and app.screen.reviewed is None

    play(app, steps)


def test_the_app_stays_usable_while_a_batch_runs(bench, make):  # noqa: F811
    bench.add("alpha", "beta", "gamma")
    bench.plan(beta="hang")
    app = make()

    async def steps(app, pilot):
        await choose(app, pilot, 0, 1, 2)
        await press(app, pilot, "#review-send")
        await until(pilot, lambda: bench.calls == ["alpha", "beta"])
        assert "Analyzing 2 of 3: Title beta" in text(app, "#batch-summary")
        assert "1 completed · 2 remaining" in text(app, "#batch-summary")
        assert shown_states(app) == ["Completed", "Analyzing", "Not started"]

        await pilot.press("escape")  # Browse the Library.
        library = app.screen
        assert isinstance(library, LibraryScreen)
        assert "analyzing 2 of 3" in text(app, "#library-batch")
        await until(pilot, lambda: library.sources[0].note is not None)
        library.query_one("#sources", DataTable).move_cursor(row=0)
        await pilot.pause()
        assert enabled(app, "#library-open") and not enabled(app, "#library-analyze")
        library.more_actions()
        await pilot.pause()
        offered = {button.id for button in app.screen.query(Button)}
        assert {"library-batch", "library-evidence"} <= offered
        assert not {i for i in offered if "delete" in i or "preview" in i}
        await pilot.press("escape")
        await press(app, pilot, "#library-read")  # Read a transcript.
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")

        app.action_search()  # The finished note is found, the others are not.
        await pilot.pause()
        assert isinstance(app.screen, SearchScreen)
        app.screen.query_one("#search-query", Input).value = "about"
        app.screen.run_search()
        results = app.screen.query_one("#search-results", OptionList)
        await until(pilot, lambda: results.option_count > 0)
        assert "Title alpha" in str(results.get_option_at_index(0).prompt)
        assert results.option_count == 1
        await pilot.press("escape")
        await pilot.press("escape")

        assert isinstance(app.screen, DashboardScreen)
        assert "analyzing 2 of 3" in text(app, "#dashboard-batch-status")
        app.screen.action_setup()
        await pilot.pause()
        assert not isinstance(app.screen, SetupScreen)
        await press(app, pilot, "#dashboard-batch")
        assert isinstance(app.screen, BatchScreen) and app.batch_running

        await press(app, pilot, "#batch-stop")
        assert isinstance(app.screen, Ask)
        await press(app, pilot, "#ask-now")
        await until(pilot, lambda: not app.batch_running)
        assert shown_states(app) == ["Completed", "Canceled", "Not started"]
        assert "Paused. You stopped the batch." in text(app, "#batch-summary")
        assert bench.calls == ["alpha", "beta"]

    play(app, steps)


def test_progress_that_arrives_while_a_screen_opens(bench, make):  # noqa: F811
    ids = bench.add("a", "b")
    bench.plan(a="wait")
    app = make()

    async def steps(app, pilot):
        app.start_batch(bench.root, bench.review(ids))
        await until(pilot, lambda: bench.calls == ["a"])
        opening = app.push_screen(BatchScreen(app.config))
        app.on_batch_changed()  # Not mounted yet, so it must be left alone.
        await opening
        # Even if a message is missed, the screen catches up by itself.
        app.screen.batch_changed = lambda: None
        (bench.base / "go").touch()
        await until(pilot, lambda: not app.batch_running)
        assert "Analyzing" in shown_states(app)
        del app.screen.batch_changed
        await until(pilot, lambda: shown_states(app) == ["Completed", "Completed"])
        assert "Batch finished." in text(app, "#batch-summary")

    play(app, steps)


def test_continue_needs_a_new_review_after_a_restart(bench, make):  # noqa: F811
    ids = bench.add("a", "b", "c")
    bench.plan(b="quota")
    bench.run(bench.review(ids))
    bench.plan()
    app = make(output_language="de")

    async def steps(app, pilot):
        assert isinstance(app.screen, DashboardScreen)
        assert "usage or rate limit" in text(app, "#dashboard-batch-status")
        await pilot.press("b")
        assert isinstance(app.screen, BatchScreen)
        assert shown_states(app) == ["Completed", "Failed", "Not started"]
        app.screen.query_one(DataTable).move_cursor(row=1)
        await pilot.pause()
        assert "usage or rate limit" in text(app, "#batch-detail")
        assert bench.calls == ["a", "b"]  # Opening it sends nothing.
        await press(app, pilot, "#batch-continue")
        await until(pilot, lambda: app.screen.reviewed is not None)
        details = text(app, "#review-details")
        assert "Will be sent (1)" in details and "Title c" in details
        assert (
            "Output language: source" in details and "Settings have changed" in details
        )
        app.screen.query_one("#review-retry", Checkbox).value = True
        await until(pilot, lambda: "(2)" in text(app, "#review-details"))
        await press(app, pilot, "#review-send")
        await until(pilot, lambda: not app.batch_running)
        assert shown_states(app) == ["Completed"] * 3
        assert bench.calls == ["a", "b", "b", "c"]
        await pilot.press("escape")
        assert not app.screen.query_one("#dashboard-batch").display

    play(app, steps)


def test_an_unfinished_batch_comes_first_and_can_be_discarded(bench, make):  # noqa: F811
    ids = bench.add("a", "b", "c")
    bench.plan(a="quota")
    bench.run(bench.review(ids[:2]))
    app = make()

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        app.screen.open_batch()
        await pilot.pause()
        assert isinstance(app.screen, BatchScreen)
        await press(app, pilot, "#batch-discard")
        await press(app, pilot, "#ask-discard")
        assert "discarded" in text(app, "#batch-summary")
        assert not enabled(app, "#batch-continue")
        await pilot.press("escape")
        app.screen.open_batch()
        await pilot.pause()
        assert isinstance(app.screen, ChooseBatch)

    play(app, steps)
    assert bench.calls == ["a"]


@pytest.mark.parametrize("choice", ["after", "now"])
def test_quitting_asks_and_nothing_continues(bench, make, choice):  # noqa: F811
    ids = bench.add("a", "b")
    bench.plan(a="wait" if choice == "after" else "hang")
    app = make()

    async def steps(app, pilot):
        app.start_batch(bench.root, bench.review(ids))
        await until(pilot, lambda: bench.calls == ["a"])
        await app.action_quit()
        await pilot.pause()
        assert isinstance(app.screen, Ask)
        await press(app, pilot, "#ask-keep")
        assert app.batch_running
        await app.action_quit()
        await pilot.pause()
        await press(app, pilot, f"#ask-{choice}")
        (bench.base / "go").touch()
        await until(pilot, lambda: not app.batch_running)

    play(app, steps)
    assert bench.calls == ["a"]
    found = bench.saved()
    assert found.code == "user"
    expected = "completed" if choice == "after" else "canceled"
    assert [str(i.state) for i in found.items] == [expected, "pending"]


def test_closing_the_app_ends_the_running_call(bench, make):  # noqa: F811
    ids = bench.add("a", "b")
    bench.plan(a="hang")
    app = make()

    async def steps(app, pilot):
        app.start_batch(bench.root, bench.review(ids))
        await until(pilot, lambda: bench.calls == ["a"])

    started = time.monotonic()
    play(app, steps)  # Leaves without the quit question, as a closed terminal would.
    assert time.monotonic() - started < 15
    assert [str(i.state) for i in bench.saved().items] == ["canceled", "pending"]
    time.sleep(1.2)
    assert not (bench.base / "survived").exists()


def test_screens_fit_a_small_terminal(bench, make):  # noqa: F811
    ids = bench.add(*(f"a long transcript name number {i}" for i in range(12)))
    app = make()

    def check(app, *selectors):
        for selector in selectors:
            region = app.screen.query_one(selector).region
            assert region.width and region.height, selector
            assert region.right <= 60 and region.bottom <= 20, (selector, region)

    async def steps(app, pilot):
        app.push_screen(ChooseBatch(batch.candidates(bench.root)))
        await pilot.pause()
        check(app, "#choose-show", "#choose-list", "#choose-cancel", "#choose-review")
        assert app.screen.query_one("#choose-list").region.height >= 5
        await pilot.press("escape")
        app.push_screen(ReviewBatch(app.config, ids))
        await pilot.pause()
        await until(pilot, lambda: app.screen.reviewed is not None)
        check(app, "#review-scroll", "#review-cancel", "#review-send")
        assert app.screen.query_one("#review-scroll").region.height >= 8
        await pilot.press("escape")
        bench.plan(**{"a long transcript name number 0": "quota"})
        bench.run(bench.review(ids))
        app.push_screen(BatchScreen(app.config))
        await pilot.pause()
        check(app, "#batch-summary", "#batch-items", "#batch-back", "#batch-open")
        check(app, "#batch-continue", "#batch-discard")
        assert app.screen.query_one("#batch-items").region.height >= 4
        await press(app, pilot, "#batch-discard")
        check(app, "#ask-text", "#ask-discard", "#ask-keep")

    play(app, steps, size=(60, 20))


def test_offline_engine_offers_no_batch(bench, make):  # noqa: F811
    bench.add("a")
    app = make(runtime="mock", model=None)

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        app.screen.more_actions()
        await pilot.pause()
        assert not app.screen.query("#library-batch")

    play(app, steps)
