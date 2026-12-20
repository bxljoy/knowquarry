"""Headless tests of the search screen over a small synthetic library."""

import asyncio
import json
import shutil
import threading

import pytest
from test_search import Library
from test_ui import drive, probes, text
from textual.containers import VerticalScroll
from textual.widgets import Button, Input, Markdown, OptionList, Select

from knowquarry import analysis, archive, config, library_data, search, services
from knowquarry.library_ui import LibraryScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.search_ui import SearchScreen
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import DashboardScreen, KnowQuarryApp


@pytest.fixture
def library(tmp_path):
    root = tmp_path.resolve() / "ws"
    root.mkdir()
    return Library(root)


@pytest.fixture
def app(library, tmp_path):
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=library.root), location)
    fake, _ = probes()
    return KnowQuarryApp(config_path=location, probes=fake)


def play(app, steps, size=(100, 30)):
    asyncio.run(drive(app, steps, size=size))


async def settle(app, pilot):
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()


async def look_for(app, pilot, query, scope=None):
    if scope:
        app.screen.query_one("#search-scope", Select).value = scope
        await settle(app, pilot)  # This searches too, and moves focus to its results.
    field = app.screen.query_one("#search-query", Input)
    field.value = query
    field.focus()
    await pilot.press("enter")
    await settle(app, pilot)


def shown(app):
    listing = app.screen.query_one("#search-results", OptionList)
    return [str(option.prompt) for option in listing.options]


def long_talk(library, title="Long talk", **kwargs):
    lines = [f"Ordinary sentence number {i}." for i in range(300)]
    lines[200] = "Here the needle finally appears."
    return library.transcript(title, lines, **kwargs)


def test_transcript_result_opens_at_the_matching_segment(library, app):
    long_talk(library, channel="Alpha", day="2026-02-05")

    async def steps(app, pilot):
        await pilot.click("#dashboard-search")
        await settle(app, pilot)
        assert isinstance(app.screen, SearchScreen)
        assert search.HINT in text(app, "#search-status")
        await look_for(app, pilot, "needle")
        assert shown(app) == [] and "Try Transcripts" in text(app, "#search-status")
        await look_for(app, pilot, "needle", "transcripts")
        (row,) = shown(app)
        assert "Long talk\nAlpha · 2026-02-05 · No note" in row
        assert "00:26:40  " in row and "needle" in row
        assert app.screen.query_one("#search-other", Button).disabled
        await pilot.press("enter")
        await settle(app, pilot)
        reader = app.screen
        assert isinstance(reader, TranscriptReader) and reader.timed
        view = reader.viewport
        assert view.selected_text == "Here the needle finally appears."
        top = view.scroll_offset.y
        row, _ = view.wrapped_document.location_to_offset(view.selection.start)[::-1]
        assert top <= row < top + view.size.height
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, SearchScreen) and len(shown(app)) == 1
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)

    play(app, steps)


def many_sections(library, source):
    """A note long enough that its last section starts off screen."""
    meta, rows = archive.load(library.root, source)
    filler = "This sentence only makes the section longer. " * 12
    items = [
        {"section": name, "kind": "explanation", "text": filler, "refs": ["s0001"]}
        for name in ("Overview", "Concepts", "Mechanism", "Trade-offs")
    ]
    items.append(
        {
            "section": "Limits",
            "kind": "source_claim",
            "text": "The needle is hard to find.",
            "refs": ["s0201", "s0003"],
        }
    )
    folder = library.root / "analyses" / source[6:] / archive.digest(b"long")
    analysis._save(
        folder,
        meta,
        rows,
        {"runtime": "codex", "source_id": source},
        {"schema_version": 1, "source_id": source, "items": items},
    )


def test_note_result_opens_its_section_and_its_evidence(library, app):
    source = long_talk(library)
    many_sections(library, source)

    async def steps(app, pilot):
        await pilot.press("slash")
        await settle(app, pilot)
        await look_for(app, pilot, "needle")
        (row,) = shown(app)
        assert "Limitations and uncertainty · source claim" in row
        await pilot.press("enter")
        await settle(app, pilot)
        assert isinstance(app.screen, NoteReader)
        heading = next(
            block
            for block in app.screen.query_one(Markdown).query("MarkdownH2")
            if "Limitations" in str(block.render())
        )
        panel = app.screen.query_one(VerticalScroll)
        assert panel.scroll_offset.y > 0
        assert panel.region.contains_region(heading.region)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.click("#search-other")  # Evidence
        await settle(app, pilot)
        assert isinstance(app.screen, TranscriptReader)
        assert app.screen.viewport.selected_text == "Here the needle finally appears."
        await pilot.press("escape")
        await pilot.pause()
        await look_for(app, pilot, "needle", "transcripts")
        assert "Has note" in shown(app)[0]
        await pilot.click("#search-other")  # Open note
        await settle(app, pilot)
        assert isinstance(app.screen, NoteReader)

    play(app, steps)


def test_filters_groups_and_damaged_files(library, app):
    library.transcript("Both", ["alpha omega"], channel="One", day="2026-01-05")
    library.transcript(
        "Apart", ["alpha", "filler", "omega"], channel="Two", day="2026-02-05"
    )
    broken = library.transcript("Broken", ["alpha omega broken"])
    (library.source(broken) / "segments.json").unlink()

    async def steps(app, pilot):
        await pilot.press("slash")
        await settle(app, pilot)
        await look_for(app, pilot, "alpha omega", "transcripts")
        rows = shown(app)
        assert rows[0].startswith("Both") and rows[1] == search.APART
        assert rows[2].startswith("Apart")
        status = text(app, "#search-status")
        assert "Found in 2 transcripts" in status
        assert "Could not search 1 transcript: files" in status
        app.screen.query_one("#search-channel", Select).value = "Two"
        await settle(app, pilot)
        assert shown(app)[1].startswith("Apart")
        app.screen.query_one("#search-scope", Select).value = "notes"
        await settle(app, pilot)
        assert app.screen.query_one("#search-channel", Select).value == "Two"
        app.screen.query_one("#search-channel", Select).value = ""
        app.screen.query_one("#search-to", Input).value = "2026-01-31"
        await look_for(app, pilot, "alpha omega", "transcripts")
        assert [row.split("\n")[0] for row in shown(app)] == ["Both"]
        app.screen.query_one("#search-to", Input).value = "soon"
        await look_for(app, pilot, "alpha omega")
        assert shown(app) == [] and "2026-12-31" in text(app, "#search-status")
        assert app.screen.query_one("#search-open", Button).disabled

    play(app, steps)


def test_changes_appear_without_restarting(library, app):
    source = library.transcript("First", ["needle one"])

    async def steps(app, pilot):
        await pilot.press("slash")
        await settle(app, pilot)
        await look_for(app, pilot, "needle", "transcripts")
        assert len(shown(app)) == 1
        library.transcript("Second", ["needle two"])
        batch = library_data.move_to_trash(library.root, source_ids=(source,))
        await look_for(app, pilot, "needle")
        assert [row.split("\n")[0] for row in shown(app)] == ["Second"]
        for moved in json.loads((batch / "removal.json").read_text())["moved"]:
            shutil.move(batch / moved, library.root / moved)
        # The index is kept for the session, so a new screen sees the same state.
        await pilot.press("escape")
        await pilot.press("slash")
        await settle(app, pilot)
        await look_for(app, pilot, "needle", "transcripts")
        assert len(shown(app)) == 2

    play(app, steps)


def test_library_shortcut_waits_for_a_running_analysis(library, app):
    library.transcript("Talk", ["needle"])

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await settle(app, pilot)
        app.screen.running = "busy"
        await pilot.press("slash")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        app.screen.running = None
        await pilot.press("slash")
        await settle(app, pilot)
        assert isinstance(app.screen, SearchScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)

    play(app, steps)


def test_missing_fts5_leaves_the_rest_of_the_app_working(library, app, monkeypatch):
    library.transcript("Talk", ["needle"])

    def missing(_workspace):
        raise search.Unavailable("Search needs SQLite with FTS5.")

    monkeypatch.setattr(search, "Index", missing)

    async def steps(app, pilot):
        await pilot.press("slash")
        await settle(app, pilot)
        assert "FTS5" in text(app, "#search-status")
        await pilot.press("escape")
        await pilot.click("#dashboard-library")
        await settle(app, pilot)
        assert isinstance(app.screen, LibraryScreen)

    play(app, steps)


def test_leaving_stops_preparation_and_progress_is_shown(library, app, monkeypatch):
    for i in range(3):
        library.transcript(f"Talk {i}", [f"needle {i}"])
    started, release = threading.Event(), threading.Event()
    load, read = search.transcript_view.load, []

    def slow(folder, source):
        read.append(source)
        started.set()
        assert release.wait(10)
        return load(folder, source)

    monkeypatch.setattr(search.transcript_view, "load", slow)

    async def steps(app, pilot):
        await pilot.press("slash")
        await settle(app, pilot)
        app.screen.query_one("#search-scope", Select).value = "transcripts"
        await asyncio.to_thread(started.wait, 10)
        await pilot.pause(0.5)
        assert "Preparing search… 0 of 3" in text(app, "#search-status")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)
        release.set()
        index = app.search_index(library.root)
        await asyncio.to_thread(index.channels, "transcripts")  # Waits for the lock.
        assert len(read) == 1

    play(app, steps)


def test_everything_fits_a_small_terminal_and_nothing_is_written(
    library, app, monkeypatch
):
    source = long_talk(library, channel="A channel with a fairly long name")
    library.note(source, "A needle statement that is long enough to wrap around.")

    def forbidden(*args, **kwargs):
        pytest.fail("Searching must not write or start an analysis")

    monkeypatch.setattr(archive, "publish", forbidden)
    monkeypatch.setattr(services, "analyze", forbidden)
    before = library.files()

    async def steps(app, pilot):
        await pilot.click("#dashboard-search")
        await settle(app, pilot)
        for scope in ("notes", "transcripts"):
            await look_for(app, pilot, "needle", scope)
            screen = app.screen.region
            for name in ("query", "scope", "channel", "from", "to", "status"):
                widget = app.screen.query_one(f"#search-{name}")
                assert widget.region.height and screen.contains_region(widget.region)
            for name in ("back", "open", "other"):
                assert screen.contains_region(
                    app.screen.query_one(f"#search-{name}").region
                )
            # A relabeled button must still show its whole label.
            other = app.screen.query_one("#search-other", Button)
            assert other.content_size.width >= len(str(other.label))
            assert app.screen.query_one("#search-results").size.height >= 5

    play(app, steps, size=(60, 20))
    assert library.files() == before
