"""The Find evidence screen (XIA-99): keyboard use, toggling, open and return, no engine."""

import asyncio

import pytest
from test_evidence import corpus, files  # noqa: F401  (the golden corpus fixture)
from test_ui import drive, never, probes
from textual.widgets import Input, OptionList, Static

from knowquarry import claude_plan, codex, config, services
from knowquarry.evidence_ui import FindEvidenceScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import KnowQuarryApp


@pytest.fixture
def app(corpus, tmp_path, monkeypatch):  # noqa: F811
    root, ids = corpus
    location = tmp_path / "config.toml"
    # No AI engine is set up: finding evidence must not need one.
    config.save(config.Config(workspace=root, runtime=None), location)
    monkeypatch.setattr(services, "analyze_source", never)
    monkeypatch.setattr(codex, "analyze", never)
    monkeypatch.setattr(claude_plan, "analyze", never)
    return KnowQuarryApp(config_path=location, probes=probes()[0]), root, ids


def status(app):
    return str(app.screen.query_one("#evidence-status", Static).render())


def listed(app):
    listing = app.screen.query_one("#evidence-passages", OptionList)
    return [
        str(listing.get_option_at_index(i).prompt) for i in range(listing.option_count)
    ]


async def ask(app, pilot, text, field="#evidence-question"):
    control = app.screen.query_one(field, Input)
    control.focus()
    control.value = text
    await pilot.press("enter")
    await pilot.pause()
    await app.screen.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.parametrize("size", [(120, 50), (60, 20)])
def test_find_evidence_by_keyboard_and_return_to_the_same_passage(app, size):
    app, root, _ids = app
    before = files(root)

    async def steps(app, pilot):
        await pilot.press("e")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, FindEvidenceScreen)
        await ask(app, pilot, "How can a model look up documents before it answers?")
        assert (
            screen.query_one("#evidence-terms", Input).value
            == "model look documents answers"
        )
        rows = listed(app)
        assert rows and "Retrieval augmented generation basics" in rows[0]
        assert "Note · " in rows[0] and "source claim" in rows[0]
        assert "passages from" in status(app) and "characters" in status(app)
        # Leave the first passage out, then put it back.
        await pilot.press("space")
        assert rows[0].startswith("[x]") and listed(app)[0].startswith("[ ]")
        assert f"{len(rows) - 1} of {len(rows)} passages included" in status(app)
        assert len(screen.included) == len(rows) - 1
        await pilot.press("space")
        assert len(screen.included) == len(rows)
        # Open the note at its section, and come back to the same place.
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, NoteReader)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert screen.query_one("#evidence-passages", OptionList).highlighted == 0
        # A transcript paragraph opens the transcript at its segment.
        await ask(app, pilot, "MCP", field="#evidence-terms")
        assert "Transcript, no note · s0001" in listed(app)[0]
        await pilot.press("down", "enter")
        await pilot.pause()
        reader = app.screen
        assert isinstance(reader, TranscriptReader) and reader.segment == "s0002"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert screen.query_one("#evidence-passages", OptionList).highlighted == 1
        # A paragraph of several segments opens at its first one.
        await ask(app, pilot, "photosynthesis", field="#evidence-terms")
        assert "s0001–s0003 · 00:00:00" in listed(app)[0]
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen.segment == "s0001"
        await pilot.press("escape")
        await pilot.pause()

    asyncio.run(drive(app, steps, size))
    assert files(root) == before


def test_empty_questions_and_no_matches_are_explained(app):
    app, _root, _ = app

    async def steps(app, pilot):
        app.action_evidence()
        await pilot.pause()
        await ask(app, pilot, "What is this, and why?")
        assert "Type a question" in status(app) and listed(app) == []
        await ask(app, pilot, "xylophone")
        assert "No note or transcript contains" in status(app)
        await ask(app, pilot, "Zanzibar")
        assert "Limited evidence" in status(app)
        assert "Transcript, no note" in listed(app)[0]
        many = " ".join(f"w{n}" for n in range(14))
        await ask(app, pilot, many, field="#evidence-terms")
        assert "at most 12" in status(app)

    asyncio.run(drive(app, steps))


def test_the_library_opens_find_evidence(app):
    app, _, _ = app

    async def steps(app, pilot):
        await pilot.press("l")
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        assert isinstance(app.screen, FindEvidenceScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert type(app.screen).__name__ == "LibraryScreen"

    asyncio.run(drive(app, steps))
