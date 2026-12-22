"""Library filters, sorting and counts (XIA-98). Offline: no AI, no network, no writes."""

import asyncio
import json
from argparse import Namespace
from datetime import date

import legacy
import pytest
from test_ui import drive, never, probes
from textual.widgets import Button, DataTable, Input, Select, Static

from knowquarry import archive, config, services
from knowquarry.analysis import analyze
from knowquarry.batch_ui import ChooseBatch
from knowquarry.library_filter import (
    ALL,
    LOCAL,
    UNKNOWN_CHANNEL,
    Dates,
    LibraryFilter,
    Notes,
    Sort,
    channel_options,
    note_options,
    shown,
    sort_sources,
)
from knowquarry.library_filter_ui import FilterLibrary, parse_day
from knowquarry.library_ui import NO_MATCH, LibraryScreen
from knowquarry.search_ui import SearchScreen
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import KnowQuarryApp

NOTE = services.Note("t", None, "complete", "codex", None)
PREVIEW = services.Note("t", None, "partial", "mock", None)


def src(n, *, channel=None, day=None, note=None, video=None, language="en"):
    return services.Source(
        f"local:{n * 64}",
        f"Title {n}",
        language,
        "auto",
        note,
        video,
        channel,
        date.fromisoformat(day) if day else None,
    )


SOURCES = [
    src("a", channel="Talks", day="2026-03-02", note=NOTE, video="a" * 11),
    src("b", channel="Talks", day="2025-11-30", video="b" * 11),
    src("c", channel="Labs", day="2026-03-02", note=PREVIEW, video="c" * 11),
    src("d", video="d" * 11),  # A YouTube video without channel or date.
    src("e", note=NOTE),  # A local import.
    src("f", channel="Labs", day="2024-01-01", language="fr"),
]


def ids(sources):
    return [s.source_id[6] for s in sources]


def test_filters_combine_and_unknown_values_have_their_own_bucket():
    assert ids(LibraryFilter(channel="Talks").apply(SOURCES)) == ["a", "b"]
    assert ids(LibraryFilter(channel=UNKNOWN_CHANNEL).apply(SOURCES)) == ["d"]
    assert ids(LibraryFilter(channel=LOCAL).apply(SOURCES)) == ["e"]
    assert ids(LibraryFilter(notes=Notes.NOTE).apply(SOURCES)) == ["a", "e"]
    assert ids(LibraryFilter(notes=Notes.NONE).apply(SOURCES)) == ["b", "d", "f"]
    assert ids(LibraryFilter(notes=Notes.PREVIEW).apply(SOURCES)) == ["c"]
    assert ids(LibraryFilter(dates=Dates.UNKNOWN).apply(SOURCES)) == ["d", "e"]
    ranged = LibraryFilter(dates=Dates.RANGE, since=date(2025, 12, 1))
    assert ids(ranged.apply(SOURCES)) == ["a", "c"]  # Undated ones are left out.
    assert ids(
        LibraryFilter(dates=Dates.RANGE, until=date(2025, 12, 1)).apply(SOURCES)
    ) == ["b", "f"]
    both = LibraryFilter(channel="Labs", notes=Notes.NONE, language="fr")
    assert ids(both.apply(SOURCES)) == ["f"]
    assert LibraryFilter(channel="Labs", notes=Notes.NOTE).apply(SOURCES) == []
    # A result the Library just received counts instead of the listed note.
    fresh = {SOURCES[1].source_id: NOTE}
    assert ids(
        LibraryFilter(notes=Notes.NOTE).apply(
            SOURCES, lambda s: fresh.get(s.source_id, s.note)
        )
    ) == ["a", "b", "e"]


def test_counts_are_exact_and_options_list_every_bucket():
    assert channel_options(SOURCES) == [
        ("All channels (6)", ALL),
        ("Labs (2)", "Labs"),
        ("Talks (2)", "Talks"),
        ("Local imports (1)", LOCAL),
        ("Unknown channel (1)", UNKNOWN_CHANNEL),
    ]
    assert note_options(SOURCES) == [
        ("Any note status", Notes.ANY),
        ("Has a learning note (2)", Notes.NOTE),
        ("No note (3)", Notes.NONE),
        ("Old preview only (1)", Notes.PREVIEW),
    ]
    # Without old previews, their choice isn't offered.
    assert [v for _, v in note_options(SOURCES[:2])] == [
        Notes.ANY,
        Notes.NOTE,
        Notes.NONE,
    ]
    assert shown(2, 6) == "2 of 6 transcripts" and shown(1, 1) == "1 transcript"
    assert shown(1204, 1204) == "1,204 transcripts"


def test_sorting_keeps_undated_last_and_ties_in_title_order():
    assert ids(sort_sources(SOURCES)) == list("abcdef")
    assert ids(sort_sources(SOURCES, Sort.NEWEST)) == ["a", "c", "b", "f", "d", "e"]
    assert ids(sort_sources(SOURCES, Sort.OLDEST)) == ["f", "b", "a", "c", "d", "e"]
    assert ids(LibraryFilter(sort=Sort.NEWEST, channel="Labs").apply(SOURCES)) == [
        "c",
        "f",
    ]


def test_filters_describe_themselves_and_drop_vanished_values():
    chosen = LibraryFilter(
        channel="Labs",
        notes=Notes.NONE,
        dates=Dates.RANGE,
        since=date(2026, 1, 1),
        sort=Sort.OLDEST,
    )
    assert chosen.describe() == "Labs · No note · 2026-01-01 to … · Oldest first"
    assert chosen.active and not LibraryFilter(sort=Sort.NEWEST).active
    gone = chosen.keeps([s for s in SOURCES if s.channel != "Labs"])
    assert gone.channel == ALL and gone.notes is Notes.NONE
    assert LibraryFilter(language="de").keeps(SOURCES).language == ALL


@pytest.mark.parametrize(
    ("text", "end", "day"),
    [
        ("2026-03-15", False, date(2026, 3, 15)),
        ("2026-03", False, date(2026, 3, 1)),
        ("2026-02", True, date(2026, 2, 28)),
        ("2026-12", True, date(2026, 12, 31)),
        ("2026", False, date(2026, 1, 1)),
        ("2026", True, date(2026, 12, 31)),
        ("  ", False, None),
    ],
)
def test_partial_dates_cover_their_whole_span(text, end, day):
    assert parse_day(text, end) == day


@pytest.mark.parametrize("text", ["2026-13", "15.03.2026", "26", "2026-02-30", "soon"])
def test_bad_dates_explain_the_format(text):
    with pytest.raises(ValueError, match="2026-03-15"):
        parse_day(text)


def store(root, n, **fields):
    return archive.store(
        root,
        f"Synthetic caption {n}.".encode(),
        {"format": ".txt", "title": f"Talk {n}", "caption_type": "auto", **fields},
    )["source_id"]


def video(n, channel=None, day=None):
    return {
        "provider": "youtube",
        "id": (n * 11)[:11],
        "url": f"https://www.youtube.com/watch?v={(n * 11)[:11]}",
        "channel": channel,
        "channel_id": None,
        "published_on": day,
        "date_provenance": "exact" if day else "unknown",
        "date_source": None,
    }


@pytest.fixture
def mixed(tmp_path, monkeypatch):
    """Seven transcripts with mixed metadata, one damaged one, a note and an old preview."""
    root = (tmp_path / "ws").resolve()
    root.mkdir()
    ids = {
        "a": store(root, "a", language="en", video=video("a", "Talks", "2026-03-02")),
        "b": store(root, "b", language="en", video=video("b", "Talks", "2025-11-30")),
        "c": store(root, "c", language="fr", video=video("c", "Labs", "2026-03-02")),
        "d": store(root, "d", language="en", video=video("d")),
        "e": store(root, "e", language="en"),
        "f": store(
            root, "f", language="de", video=video("f", "Labs\x1b[31m", "2024-01-01")
        ),
        "g": store(root, "g", language="en", video=video("g", "Talks", "2026-01-10")),
    }
    legacy.preview(root, ids["c"])
    candidate = tmp_path / "note.json"
    candidate.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source_id": ids["a"],
                "items": [
                    {
                        "section": "Walkthrough",
                        "kind": "source_claim",
                        "refs": ["s0001"],
                        "span": ["s0001", "s0001"],
                        "text": "About a",
                    }
                ],
            }
        )
    )
    analyze(
        root,
        Namespace(
            source_id=ids["a"], profile="general", timeout=10, candidate=candidate
        ),
    )
    damaged = store(root, "h", language="en")
    (root / "sources" / "local" / damaged[6:] / "metadata.json").chmod(0o600)
    (root / "sources" / "local" / damaged[6:] / "metadata.json").write_text("{}")
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=root, runtime="codex", model="m"), location)
    for name in ("analyze_source", "acquire_video"):
        monkeypatch.setattr(services, name, never)
    return root, location, ids


def test_listing_reads_channel_and_date_and_counts_damaged_sources(mixed):
    root, _, ids = mixed
    listed = {s.source_id: s for s in services.list_sources(root)}
    assert len(listed) == 7 and services.unlisted_sources(root, listed.values()) == 1
    assert listed[ids["a"]].channel == "Talks"
    assert listed[ids["a"]].published_on == date(2026, 3, 2)
    assert listed[ids["d"]].channel is None and listed[ids["d"]].published_on is None
    assert listed[ids["e"]].video_id is None
    assert (
        listed[ids["f"]].channel == "Labs [31m"
    )  # Control characters never reach the screen.


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def rows(library):
    table = library.query_one("#sources", DataTable)
    return [str(table.get_row_at(i)[1]) for i in range(table.row_count)]


def shown_line(app):
    return str(app.screen.query_one("#library-shown", Static).render())


async def choose(app, pilot, **values):
    dialog = app.screen
    assert isinstance(dialog, FilterLibrary)
    for name, value in values.items():
        control = dialog.query_one(f"#filter-{name}")
        control.value = value
        await pilot.pause()


@pytest.mark.parametrize("size", [(120, 50), (60, 20)])
def test_library_filters_keep_their_place_across_readers(mixed, size):
    root, location, _ids = mixed
    before = files(root)

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        assert isinstance(library, LibraryScreen)
        assert shown_line(app) == "7 transcripts · 1 unreadable, not listed"
        # Even a short terminal keeps several rows of the list in view.
        assert library.query_one("#sources", DataTable).region.height >= 7
        await pilot.press("f")
        await choose(app, pilot, channel="Talks", notes=Notes.NONE, sort=Sort.NEWEST)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert app.screen is library
        assert rows(library) == ["Talk g", "Talk b"]
        assert shown_line(app) == (
            "2 of 7 transcripts · Talks · No note · Newest first · 1 unreadable, not listed"
        )
        table = library.query_one("#sources", DataTable)
        # Dates show when they order the list, unless the terminal is narrow.
        third = table.columns[list(table.columns)[2]].label.plain
        assert third == ("Published" if size[0] >= 80 else "Captions")
        table.move_cursor(row=1)
        await pilot.pause()
        library.query_one("#library-read", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is library and table.cursor_row == 1
        assert rows(library) == ["Talk g", "Talk b"]
        # Leaving the Library and coming back keeps the filter for this session.
        await pilot.press("escape")
        app.screen.action_library()
        await pilot.pause()
        assert rows(app.screen) == ["Talk g", "Talk b"]
        # No match explains itself, and Clear all brings everything back.
        await pilot.press("f")
        await choose(app, pilot, notes=Notes.PREVIEW)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(app.screen) == []
        assert str(app.screen.query_one("#library-status", Static).render()) == NO_MATCH
        await pilot.press("f")
        app.screen.query_one("#filter-clear", Button).press()
        await pilot.pause()
        assert len(rows(app.screen)) == 7
        assert str(app.screen.query_one("#library-status", Static).render()) == ""

    asyncio.run(
        drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps, size)
    )
    assert files(root) == before


def test_date_range_and_language_work_together_and_bad_dates_stay_in_the_dialog(mixed):
    _root, location, _ids = mixed

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        library.query_one("#library-language", Select).value = "en"
        await pilot.pause()
        assert shown_line(app).startswith("5 of 7 transcripts · English")
        await pilot.press("f")
        await choose(app, pilot, dates=Dates.RANGE)
        assert app.screen.query_one("#filter-range").display
        app.screen.query_one("#filter-since", Input).value = "March"
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, FilterLibrary)
        assert "2026-03-15" in str(
            app.screen.query_one("#filter-problem", Static).render()
        )
        app.screen.query_one("#filter-since", Input).value = "2026"
        app.screen.query_one("#filter-until", Input).value = "2025"
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert "after the end" in str(
            app.screen.query_one("#filter-problem", Static).render()
        )
        app.screen.query_one("#filter-until", Input).value = "2026-02"
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert app.screen is library
        assert rows(library) == [
            "Talk g"
        ]  # English, published January or February 2026.
        assert "2026-01-01 to 2026-02-28" in shown_line(app)
        await pilot.press("f")
        app.screen.query_one("#filter-cancel", Button).press()
        await pilot.pause()
        assert rows(library) == ["Talk g"]  # Cancel changes nothing.
        await pilot.press("f")
        await choose(app, pilot, dates=Dates.UNKNOWN)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(library) == ["Talk d", "Talk e"]

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps))


def test_notes_old_previews_and_deleted_sources_stay_consistent(mixed):
    root, location, ids = mixed

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        await pilot.press("f")
        await choose(app, pilot, channel="Labs [31m")
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(library) == ["Talk f"]
        # The only transcript of that channel is deleted: the filter stops filtering.
        services.remove_sources(root, [ids["f"]])
        library.refresh_sources()
        await pilot.pause()
        assert library.filter.channel == ALL and len(rows(library)) == 6
        assert shown_line(app) == "6 transcripts · 1 unreadable, not listed"
        await pilot.press("f")
        await choose(app, pilot, notes=Notes.NOTE)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(library) == ["Talk a"]
        await pilot.press("f")
        await choose(app, pilot, notes=Notes.PREVIEW)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(library) == ["Talk c"]

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps))


def test_a_new_import_clears_filters_that_would_hide_it(mixed, tmp_path):
    root, location, _ids = mixed

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        await pilot.press("f")
        await choose(app, pilot, channel="Talks", sort=Sort.OLDEST)
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        new = store(root, "n", language="en")
        library.refresh_sources(select=new)
        await pilot.pause()
        assert library.filter == LibraryFilter(sort=Sort.OLDEST)
        assert library.selection().source_id == new
        assert "Filters were cleared" in str(
            library.query_one("#library-status", Static).render()
        )

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps))


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
@pytest.mark.parametrize(
    "name",
    [
        "Dev [Talks]",  # Brackets that look like a style.
        "[bold red]Loud[/bold red]",  # Valid markup.
        "[@click=app.quit]Quit[/]",  # Markup that would run an action.
        "Dev [/talks]",  # A closing tag without an opening one.
        "[red",  # Never closed.
        "a]b[[c]] \\[d]",
        "50% & <b>$x</b> *y* `z`",
        "机器学习【讲座】",
        "Café [é] 🎙️ العربية",
    ],
)
def test_channel_names_are_shown_as_written_and_can_be_chosen(tmp_path, name, size):
    root = (tmp_path / "ws").resolve()
    root.mkdir()
    store(root, "a", language="en", video=video("a", name))
    store(root, "b", language="en", video=video("b", "Other"))
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=root, runtime="codex", model="m"), location)

    def label(app, control):
        return str(app.screen.query_one(f"{control} #label", Static).render())

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        await pilot.press("f")
        control = app.screen.query_one("#filter-channel", Select)
        control.expanded = True  # Draws every name in the open list.
        await pilot.pause()
        control.expanded = False
        await choose(app, pilot, channel=name)
        assert label(app, "#filter-channel") == f"{name} (1)"
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert app.screen is library and rows(library) == ["Talk a"]
        assert shown_line(app) == f"1 of 2 transcripts · {name}"
        await pilot.press("f")  # Opened again, it still shows the choice.
        await pilot.pause()
        assert label(app, "#filter-channel") == f"{name} (1)"
        await pilot.press("escape")
        # The other places to choose a channel.
        library.open_batch()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, ChooseBatch)
        app.screen.query_one("#choose-channel", Select).value = name
        await pilot.pause()
        assert label(app, "#choose-channel") == name
        await pilot.press("escape")
        app.push_screen(SearchScreen(root))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        app.screen.show_channels([name, "Other"], name)
        app.screen.query_one("#search-channel", Select).value = name
        await pilot.pause()
        assert label(app, "#search-channel") == name

    asyncio.run(
        drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps, size)
    )
