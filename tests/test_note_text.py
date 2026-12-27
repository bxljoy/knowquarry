"""Control characters in note text reach neither saved files nor the terminal.

A model repeats what its source says, so its text is untrusted. An ESC would otherwise be
run by the terminal, and a bidirectional override can show words in another order.
"""

import asyncio
import json
import re
from contextlib import closing
from types import SimpleNamespace

import pytest
from legacy import extracts
from textual.app import App

from knowquarry import analysis, answers, archive, note_access, search, services
from knowquarry.evidence import NoteRef
from knowquarry.notes_ui import EvidenceScreen, NoteReader

BIDI = [chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))]
CONTROLS = [chr(c) for c in (*range(0x20), *range(0x7F, 0xA0)) if chr(c) not in "\n\t"]
UNSAFE = re.compile("[" + re.escape("".join(CONTROLS + BIDI)) + "]")
DIRTY = (
    "Checks\x00 the \x1b[31mred\x1b[0m \x9b2Jgoal \u202eand\u202c \u2066limits\u2069."
)
CLEAN = "Checks  the  [31mred [0m  2Jgoal and limits."


def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    transcript = tmp_path / "talk.txt"
    transcript.write_text("Evaluation checks whether the artifact meets the goal.")
    return root, services.import_file(root, services.ImportRequest(transcript))


def answer(root, source_id, text):
    candidate = extracts(root, source_id)
    candidate["items"][0]["text"] = text
    return candidate


def request(tmp_path, root, source_id, text):
    result = tmp_path / "result.json"
    result.write_text(json.dumps(answer(root, source_id, text)))
    return SimpleNamespace(
        source_id=source_id, profile="general", timeout=10, candidate=result
    )


def save(tmp_path, text):
    root, source_id = workspace(tmp_path)
    note = services.analyze_source(root, request(tmp_path, root, source_id, text)).path
    return root, note


def save_as_before(tmp_path, text, extra=()):
    """A note stored exactly as version 0.4.0 did, with its text unchanged."""
    root, source_id = workspace(tmp_path)
    args = request(tmp_path, root, source_id, text)
    args.provider = None
    prepared = analysis.prepare(root.resolve(), args, None, None)
    candidate = answer(root, source_id, text)
    candidate["items"] += extra
    archive.publish(
        prepared.target,
        {
            "manifest.json": archive.encode(prepared.manifest),
            "analysis.json": archive.encode(candidate),
            "validation.json": archive.encode(
                analysis.validate(candidate, source_id, prepared.rows)
            ),
            "learning-notes.md": f"# talk\n\n{text}\n".encode(),
        },
    )
    return root, prepared.target / "learning-notes.md", args


def saved_text(note):
    return json.loads((note.parent / "analysis.json").read_bytes())["items"][0]["text"]


@pytest.mark.parametrize("char", CONTROLS + BIDI, ids=lambda c: f"U+{ord(c):04X}")
def test_no_unsafe_character_is_saved(tmp_path, char):
    _, note = save(tmp_path, f"before{char}after")
    assert not UNSAFE.search(saved_text(note))
    assert not UNSAFE.search(note.read_text())
    assert re.search(r"before ?after", note.read_text())


def test_cleaning_keeps_every_visible_character(tmp_path):
    _, note = save(tmp_path, DIRTY)
    assert saved_text(note) == CLEAN


@pytest.mark.parametrize(
    "text",
    [
        "First line\nsecond line\n\n\tindented",
        "می\u200cخواهم \u200fשלום\u200e",  # Joiners and marks change real words.
        "👩\u200d💻 café — “quoted”",
    ],
)
def test_ordinary_text_is_saved_unchanged(tmp_path, text):
    _, note = save(tmp_path, text)
    assert saved_text(note) == text


def test_windows_line_endings_stay_line_breaks(tmp_path):
    _, note = save(tmp_path, "First\r\nsecond")
    assert saved_text(note) == "First\nsecond"


def test_a_control_character_cannot_hide_a_heading(tmp_path):
    _, note = save(tmp_path, "\u202e\x00# Not a heading")
    assert "\n\\# Not a heading" in note.read_text()


@pytest.mark.parametrize("text", ["\x00", "\x1b \x9b", "\u202e\u2066\n"])
def test_text_with_nothing_to_read_is_rejected_like_blank_text(tmp_path, text):
    root, source_id = workspace(tmp_path)
    with pytest.raises(archive.Failure, match="Invalid item"):
        services.analyze_source(root, request(tmp_path, root, source_id, text))
    assert not list((root / "analyses").rglob("*.md"))


def test_a_title_cannot_carry_controls_into_the_note(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    transcript = tmp_path / "talk.txt"
    transcript.write_text("Evaluation checks the goal.")
    source_id = services.import_file(
        root, services.ImportRequest(transcript, title="A \x1b[31mred \u202etalk")
    )
    args = request(tmp_path, root, source_id, "Fine.")
    note = services.analyze_source(root, args).path
    assert not UNSAFE.search(note.read_text())


def test_the_same_result_reuses_its_note(tmp_path):
    root, source_id = workspace(tmp_path)
    args = request(tmp_path, root, source_id, DIRTY)
    note = services.analyze_source(root, args).path
    assert services.analyze_source(root, args).path == note


@pytest.mark.parametrize("text", [DIRTY, "\x00"])
def test_earlier_notes_still_open_and_are_not_rewritten(tmp_path, text):
    root, note, args = save_as_before(tmp_path, text)
    before = {p: p.read_bytes() for p in note.parent.iterdir()}
    assert services.analyze_source(root, args).path == note
    assert not UNSAFE.search(note_access.reading(root, note).markdown)
    assert not UNSAFE.search(note_access.evidence(root, note))
    assert {p: p.read_bytes() for p in note.parent.iterdir()} == before


def test_evidence_cleans_the_cited_transcript_and_title(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    transcript = tmp_path / "talk.txt"
    transcript.write_text("Source \x1b[31mred \u202etext")
    source_id = services.import_file(
        root, services.ImportRequest(transcript, title="A \x9b2J \u202etalk")
    )
    args = request(tmp_path, root, source_id, "Fine.")
    note = services.analyze_source(root, args).path
    shown = note_access.evidence(root, note)
    assert "red text" in shown and not UNSAFE.search(shown)


def drawn(app):
    """The text sent to the terminal, without the styling Textual adds itself."""
    strips = app.screen._compositor.render_strips()
    return "\n".join("".join(segment.text for segment in strip) for strip in strips)


@pytest.mark.parametrize("screen", [NoteReader, EvidenceScreen])
@pytest.mark.parametrize("stored", [save, save_as_before])
def test_nothing_unsafe_reaches_the_terminal(tmp_path, screen, stored):
    root, note = stored(tmp_path, DIRTY)[:2]

    async def steps():
        app = App()
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(screen(root, note))
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            shown = drawn(app)
            assert "red" in shown and "limits" in shown
            assert not UNSAFE.search(shown.replace("\n", " "))

    asyncio.run(steps())


@pytest.mark.parametrize("stored", [save, save_as_before])
def test_search_reads_clean_statements(tmp_path, stored):
    root = stored(tmp_path, DIRTY)[0]
    with closing(search.Index(root)) as index:
        (hit,) = index.search("notes", "limits").hits
    snippet = "".join(piece for piece, _ in hit.matches[0].snippet)
    assert "limits" in snippet and not UNSAFE.search(snippet)


def test_a_saved_answer_finds_its_earlier_statement_unchanged(tmp_path):
    root, note, args = save_as_before(tmp_path, DIRTY)
    ref = NoteRef(
        args.source_id, note.parent.name, 0, "Walkthrough", "source_claim", ("s0001",)
    )
    # An answer saved before notes were cleaned: its fingerprint is of the archived text.
    cited = SimpleNamespace(
        id="E1",
        ref=ref,
        source_id=args.source_id,
        fingerprint=archive.digest(DIRTY.encode()),
    )
    states = answers.freshness(root.resolve(), SimpleNamespace(items=[cited]))
    assert states["E1"] is answers.Freshness.CURRENT


@pytest.mark.parametrize("char", ["\u202e", "\u2066", "\x00", "\x1b", "\x9b"])
def test_an_address_cannot_carry_controls_into_the_note(tmp_path, char):
    root = tmp_path / "workspace"
    root.mkdir()
    transcript = tmp_path / "talk.txt"
    transcript.write_text("Evaluation checks the goal.")
    origin = f"https://example.test/a{char}b"
    source_id = services.import_file(
        root, services.ImportRequest(transcript, origin=origin)
    )
    args = request(tmp_path, root, source_id, "Fine.")
    note = services.analyze_source(root, args).path
    assert "https://example.test/a" in note.read_text()
    assert not UNSAFE.search(note.read_text())
    read = note_access.reading(root, note)
    assert read.url is None and not UNSAFE.search(read.markdown)


@pytest.mark.parametrize("blank", ["\x00", "\u202e"])
def test_a_citation_after_an_unreadable_statement_opens_the_right_one(tmp_path, blank):
    extra = [
        {"section": "Concepts", "kind": "explanation", "text": text, "refs": ["s0001"]}
        for text in (blank, "The cited statement.", "Another one.")
    ]
    root, note, args = save_as_before(tmp_path, "Fine.", extra)
    ref = NoteRef(
        args.source_id, note.parent.name, 2, "Concepts", "explanation", ("s0001",)
    )
    ordinal = answers.note_ordinal(root.resolve(), ref)

    async def steps():
        app = App()
        async with app.run_test(size=(120, 50)) as pilot:
            reader = NoteReader(root, note, "Concepts", ordinal)
            app.push_screen(reader)
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert reader.shown.source.strip() == "The cited statement."

    asyncio.run(steps())
