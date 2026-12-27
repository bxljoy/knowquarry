"""Control characters in a transcript stay in its archive and never reach the terminal.

Archives are immutable, so transcript text, titles and channels are cleaned when shown.
"""

import asyncio
import json
from argparse import Namespace
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_note_text import BIDI, CONTROLS, UNSAFE, drawn
from test_ui import library_app
from textual.widgets import Input

from knowquarry import answers, archive, batch, cli, config, evidence, search, services
from knowquarry import transcript_view as view
from knowquarry.ask_ui import EvidenceDetailsScreen, _cite_summary, _format_sources
from knowquarry.evidence import TranscriptRef
from knowquarry.evidence_ui import FindEvidenceScreen
from knowquarry.library_filter_ui import FilterLibrary
from knowquarry.library_ui import LibraryScreen
from knowquarry.notes_ui import OriginalTranscript
from knowquarry.search_ui import SearchScreen
from knowquarry.transcript_ui import TranscriptReader

DIRTY = "The \x1b[31mred\x1b[0m \x9b2Jgoal \u202eand\u202c \u2066limits\u2069."
TITLE = "A \x1b[31mred \u202etalk"
CHANNEL = "The \x9b2J\u2066Lab"


def store(root, *texts, step=2_000):
    """An archived, timed transcript with one segment per text."""
    rows = [
        {"startMs": i * step, "endMs": i * step + 1_000, "text": text}
        for i, text in enumerate(texts)
    ]
    fields = {
        "format": ".json",
        "title": TITLE,
        "language": "en",
        "caption_type": "manual",
        "video": {"channel": CHANNEL},
    }
    raw = json.dumps({"segments": rows}).encode()
    return archive.store(root.resolve(), raw, fields)["source_id"]


def show(app, screen, check):
    """Open a screen, then check it once its workers are done."""

    async def steps():
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(screen)
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            await check(screen, pilot)

    asyncio.run(steps())


def safe(app, *words):
    shown = drawn(app)
    for word in words:
        assert word in shown
    assert not UNSAFE.search(shown.replace("\n", " "))


@pytest.mark.parametrize("char", CONTROLS + BIDI, ids=lambda c: f"U+{ord(c):04X}")
def test_no_unsafe_character_is_in_the_reading_view(tmp_path, char):
    source_id = store(tmp_path, f"before{char}after")
    document = view.read(tmp_path, source_id)
    for timed in (False, True):
        (block,) = document.blocks(timed)
        assert not UNSAFE.search(block.prefix + block.text)
        assert block.text in ("beforeafter", "before after")


def test_the_title_and_details_are_clean(tmp_path):
    document = view.read(tmp_path, store(tmp_path, "Fine."))
    assert document.title == "A [31mred talk"
    assert document.details.startswith("The 2JLab · English")


def test_ordinary_text_is_shown_unchanged(tmp_path):
    text = "می\u200cخواهم \u200fשלום\u200e 👩\u200d💻 café"
    (block,) = view.read(tmp_path, store(tmp_path, text)).blocks()
    assert block.text == text


def test_reading_changes_no_archived_file(tmp_path):
    source_id = store(tmp_path, DIRTY)
    folder = services.transcript_folder(tmp_path, source_id)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    view.read(tmp_path, source_id)
    with closing(search.Index(tmp_path)) as index:
        assert index.search("transcripts", "limits").hits
    assert archive.load(tmp_path, source_id)[1][0]["text"] == DIRTY
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_the_original_transcript_is_drawn_clean(tmp_path, newline):
    app, root = library_app(tmp_path)
    original = root / "original.txt"
    original.write_bytes(f"First\tline{newline}{DIRTY}".encode())

    async def check(_screen, _pilot):
        safe(app, "First", "red", "limits")
        lines = drawn(app).splitlines()
        assert not any("First" in line and "limits" in line for line in lines)

    show(app, OriginalTranscript(original), check)


@pytest.mark.parametrize("segment", [None, "s0002"])
def test_the_transcript_reader_is_drawn_clean(tmp_path, segment):
    app, root = library_app(tmp_path)
    source_id = store(root, DIRTY, " ".join([DIRTY] * 5))

    async def check(reader, pilot):
        safe(app, "red", "limits", "talk", "Lab")
        reader.action_toggle_mode()
        await pilot.pause()
        safe(app, "red", "limits")

    show(app, TranscriptReader(root, source_id, segment), check)


@pytest.mark.parametrize("blank", ["\x1b", "\u202e", "\x9b \u2066"])
def test_a_segment_after_an_unreadable_one_opens_at_the_right_text(tmp_path, blank):
    app, root = library_app(tmp_path)
    # The step makes every segment its own paragraph.
    source_id = store(root, "One.", blank, "Three.", "Four.", step=60_000)

    async def check(reader, pilot):
        assert reader.viewport.selected_text == "Three."
        reader.search_term = "Four"
        for _ in range(2):
            reader._update_matches()
            reader.action_next_match()
            assert reader.viewport.selected_text == "Four"
            assert len(reader.matches) == 1
            reader.action_toggle_mode()
            await pilot.pause()

    show(app, TranscriptReader(root, source_id, "s0003"), check)


def test_every_segment_offset_points_at_its_own_text(tmp_path):
    source_id = store(tmp_path, DIRTY, "\x1b", f"\u202e{DIRTY}", "Last.")
    document = view.read(tmp_path, source_id)
    (block,) = document.blocks()
    for segment, offset in zip(document.segments, block.offsets, strict=True):
        assert block.text[offset:].startswith(segment.text)


def test_search_shows_clean_text_and_the_right_segment(tmp_path):
    # Removed characters before a match must not move it into another segment.
    source_id = store(
        tmp_path, "\u202e\u2066\u2069\u202c" * 9 + "One", "\x1b", "t\u202eop"
    )
    with closing(search.Index(tmp_path)) as index:
        (hit,) = index.search("transcripts", "top").hits
        assert index.channels("transcripts") == [hit.channel]
    (match,) = hit.matches
    assert hit.source_id == source_id
    assert (match.segments, match.start_ms) == (("s0003",), 4_000)
    assert [text for text, marked in match.snippet if marked] == ["top"]
    snippet = "".join(text for text, _ in match.snippet)
    assert not UNSAFE.search(snippet + hit.title + hit.channel)


@pytest.mark.parametrize("as_json", [False, True])
def test_command_line_search_is_clean(tmp_path, as_json):
    store(tmp_path, DIRTY)
    args = Namespace(
        scope="transcripts",
        query=["limits"],
        channel=None,
        since=None,
        until=None,
        limit=5,
        json=as_json,
    )
    found = cli.find(tmp_path, args)
    shown = json.dumps(found, ensure_ascii=False) if as_json else found
    assert "limits" in shown and not UNSAFE.search(shown.replace("\n", " "))


@pytest.mark.parametrize(
    "screen, field",
    [(SearchScreen, "#search-query"), (FindEvidenceScreen, "#evidence-question")],
)
def test_search_and_evidence_are_drawn_clean(tmp_path, screen, field):
    app, root = library_app(tmp_path)
    store(root, DIRTY)

    async def check(opened, pilot):
        if screen is SearchScreen:
            opened.query_one("#search-scope").value = search.Scope.TRANSCRIPTS
        control = opened.query_one(field, Input)
        control.value = "limits"
        control.focus()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        safe(app, "red", "talk")

    show(app, screen(root), check)


def packet(root, source_id):
    with closing(search.Index(root)) as index:
        found = evidence.gather(index, ("limits",))
    assert [p.source_id for p in found.passages] == [source_id]
    return answers.pack(root, "What are the limits?", found.passages)


def test_what_is_sent_is_clean_so_it_can_be_shown_exactly(tmp_path):
    sent = packet(tmp_path, store(tmp_path, DIRTY))
    payload = archive.encode(sent.payload()).decode()
    assert "limits" in payload and not UNSAFE.search(payload.replace("\n", " "))
    assert not UNSAFE.search(_format_sources(sent))


def test_an_unchanged_transcript_stays_current_in_a_saved_answer(tmp_path):
    source_id = store(tmp_path, DIRTY, "Second.")
    new = packet(tmp_path, source_id).items[0]
    # An answer saved before transcripts were cleaned has the archived text's fingerprint.
    archived = " ".join(DIRTY.split()) + "\nSecond."
    assert new.fingerprint == answers.fingerprint(archived)
    states = answers.freshness(tmp_path, SimpleNamespace(items=[new]))
    assert states == {"E1": answers.Freshness.CURRENT}


def test_evidence_of_an_earlier_saved_answer_is_drawn_clean(tmp_path):
    app, root = library_app(tmp_path)
    source_id = store(root, DIRTY)
    ref = TranscriptRef(source_id, "s0001", "s0001", 0)
    item = answers.Item(
        "E1", False, source_id, TITLE, CHANNEL, None, DIRTY, ref, "0" * 64
    )
    saved = answers.Packet("What?", (item,))
    assert not UNSAFE.search(_cite_summary(item, answers.Freshness.CURRENT))

    async def check(_screen, _pilot):
        safe(app, "red", "limits", "talk")

    show(app, EvidenceDetailsScreen(root, saved, {}), check)


def test_library_titles_and_channels_are_drawn_clean(tmp_path):
    app, root = library_app(tmp_path)
    source_id = store(root, DIRTY)
    (source,) = services.list_sources(root)
    assert not UNSAFE.search(source.channel)
    (candidate,) = batch.candidates(root)
    assert candidate.source.source_id == source_id
    assert not UNSAFE.search(candidate.channel)

    async def check(screen, pilot):
        safe(app, "talk")
        app.push_screen(FilterLibrary([source], screen.filter, lambda _: None))
        await pilot.pause()
        app.screen.query_one("#filter-channel").action_show_overlay()
        await pilot.pause()
        safe(app, "Lab")

    show(app, LibraryScreen(config.load(app.config_path)), check)


def test_the_dashboard_lists_clean_note_titles(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    source_id = store(root, DIRTY)
    item = {
        "section": "Concepts",
        "kind": "source_claim",
        "refs": ["s0001"],
        "text": "Fine.",
    }
    result = tmp_path / "result.json"
    result.write_text(
        json.dumps({"schema_version": 1, "source_id": source_id, "items": [item]})
    )
    services.analyze_source(
        root,
        SimpleNamespace(
            source_id=source_id, profile="general", timeout=10, candidate=result
        ),
    )
    (note,) = services.recent_notes(root)
    assert note.title == "A [31mred talk"
