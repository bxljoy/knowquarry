"""Ask (XIA-102): one reviewed send, the answer reader, citations and saved answers.

Synthetic evidence and a fake Codex only. Nothing here calls a model or opens the
maintainer's workspace.
"""

import asyncio
import json
import shutil

import pytest
from fake_codex import FakeCodex
from test_answers import INJECTION, answer, claim
from test_evidence import note, store
from test_ui import drive, never, probes
from textual.widgets import Button, Input, OptionList, Static

from knowquarry import answers, codex, config, services
from knowquarry.ask_ui import AnswerReader, AskScreen, ConfirmAsk, SavedAnswers
from knowquarry.batch_ui import Ask as Choose
from knowquarry.notes_ui import NoteReader
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import DashboardScreen, KnowQuarryApp

MODEL = "gpt-6.2-sol"
QUESTION = "Is BM25 still useful?"


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    a = store(
        root,
        "Retrieval basics",
        ["Retrieval uses an index.", "BM25 ranks."],
        video="vidA",
    )
    b = store(
        root, "Ranking talk", ["Rankers reorder.", "BM25 is a baseline."], video="vidB"
    )
    c = store(root, "Raw interview", [f"BM25 came up. {INJECTION}"], video="vidC")
    cands = tmp_path / "cands"
    cands.mkdir()
    note(
        root,
        a,
        [
            ("Concepts", "BM25 ranks passages by term frequency."),
            ("Concepts", "An inverted index maps terms to passages."),
        ],
        cands,
    )
    note(
        root,
        b,
        [
            ("Concepts", "BM25 is a strong lexical baseline."),
            ("Concepts", "Neural rankers often beat BM25."),
        ],
        cands,
    )
    return root, {"a": a, "b": b, "c": c}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    found = FakeCodex(tmp_path / "codex-bin")
    monkeypatch.setenv("PATH", f"{found.folder}:/usr/bin:/bin")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fixture-never-send")
    (found.folder / "answer.json").write_text(json.dumps(answer()))
    return found


def make_app(root, tmp_path, monkeypatch, runtime="codex"):
    location = tmp_path / "config.toml"
    config.save(
        config.Config(
            workspace=root, runtime=runtime, model=MODEL if runtime else None
        ),
        location,
    )
    monkeypatch.setattr(services, "analyze_source", never)
    monkeypatch.setattr(codex, "analyze", never)
    return KnowQuarryApp(config_path=location, probes=probes()[0])


@pytest.fixture
def app(library, fake, tmp_path, monkeypatch):
    root, ids = library
    return make_app(root, tmp_path, monkeypatch), root, ids, fake


def status(app, selector="#evidence-status"):
    return str(app.screen.query_one(selector, Static).render())


async def settle(app, pilot):
    await pilot.pause()
    await app.screen.workers.wait_for_complete()
    await pilot.pause()


async def ask(app, pilot, text=QUESTION):
    await pilot.press("a")
    await pilot.pause()
    assert isinstance(app.screen, AskScreen)
    control = app.screen.query_one("#evidence-question", Input)
    control.focus()
    control.value = text
    await pilot.press("enter")
    await settle(app, pilot)
    app.screen.query_one("#evidence-passages").focus()


async def review(app, pilot):
    await pilot.press("g")
    await settle(app, pilot)
    for _ in range(20):  # The engine check runs in the background.
        if isinstance(app.screen, ConfirmAsk) and app.screen.reviewed is not None:
            break
        await pilot.pause(0.05)
        await app.screen.workers.wait_for_complete()
    assert isinstance(app.screen, ConfirmAsk)
    return app.screen


async def send(app, pilot):
    dialog = await review(app, pilot)
    reviewed = dialog.reviewed
    assert not dialog.query_one("#ask-send", Button).disabled
    dialog.query_one("#ask-send", Button).press()
    await pilot.pause()
    ask_screen = app.screen
    for _ in range(100):
        await pilot.pause(0.05)
        if not isinstance(app.screen, AskScreen) or ask_screen.sending is None:
            break
    await settle(app, pilot)
    return reviewed


def answers_saved(root):
    folder = root / ".knowquarry" / "answers"
    return sorted(folder.glob("*.json")) if folder.exists() else []


# Review and send.


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_review_then_cancel_sends_nothing(app, size):
    app, root, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        dialog = await review(app, pilot)
        details = status(app, "#ask-details")
        assert f"Question: {QUESTION}" in details
        assert "passages from 3 sources" in details and "without a note" in details
        assert f"Request size: {dialog.reviewed.size:,} bytes" in details
        assert "OpenAI via Codex" in details and MODEL in details
        assert "not checked for meaning" in status(app, "#ask-disclosure")
        sent = status(app, "#ask-sent")
        assert dialog.reviewed.payload.decode() in sent and "untrusted" in sent
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        assert "Nothing left this computer" in status(app)

    asyncio.run(drive(app, steps, size=size))
    assert fake.calls == [] and answers_saved(root) == []


def test_send_dispatches_exactly_the_reviewed_bytes_once(app):
    app, root, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        reviewed = await send(app, pilot)
        (call,) = fake.sent
        assert call["stdin"].encode() == reviewed.payload
        assert call["argv"][-1] == reviewed.prompt
        assert call["schema"] == answers.SCHEMA
        assert "--ephemeral" in call["argv"] and "OPENAI_API_KEY" not in call["env"]
        assert isinstance(app.screen, AnswerReader)
        assert app.screen.saved.id is not None

    asyncio.run(drive(app, steps))
    (saved,) = answers_saved(root)
    assert json.loads(saved.read_text())["engine"] == "codex"


def test_leaving_passages_out_sends_only_the_rest(app):
    app, _, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        total = len(app.screen.found.passages)
        await pilot.press("space")  # Leave the first one out.
        reviewed = await send(app, pilot)
        assert len(reviewed.packet.items) == total - 1
        (call,) = fake.sent
        sent = json.loads(call["stdin"])["evidence"]
        assert [e["text"] for e in sent] == [i.text for i in reviewed.packet.items]
        assert [e["id"] for e in sent] == [f"E{n}" for n in range(1, total)]

    asyncio.run(drive(app, steps))


def test_a_changed_question_or_selection_needs_a_new_review(app):
    app, root, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        screen = app.screen
        dialog = await review(app, pilot)
        reviewed, passages = dialog.reviewed, screen.included
        await pilot.press("escape")
        await pilot.pause()
        # A different question typed but not searched for yet.
        screen.query_one("#evidence-question", Input).value = "Something else?"
        screen.after_review(reviewed, QUESTION, passages)
        assert "changed" in status(app) and screen.sending is None
        await pilot.press("g")
        await pilot.pause()
        assert "Press Enter to find evidence" in status(app)
        # The same question, but another selection.
        screen.query_one("#evidence-question", Input).value = QUESTION
        screen.excluded = {1}
        screen.after_review(reviewed, QUESTION, passages)
        assert "changed" in status(app) and screen.sending is None

    asyncio.run(drive(app, steps))
    assert fake.calls == [] and answers_saved(root) == []


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("quota", "quota_exhausted"),
        ("signed-out", "auth_mismatch"),
        ("tool", "tool_use_detected"),
        ("no-output", "invalid_response"),
    ],
)
def test_engine_failures_show_their_message_once_and_keep_nothing(app, mode, expected):
    app, root, _, fake = app
    fake.mode(mode)

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        assert isinstance(app.screen, AskScreen)
        assert expected in status(app) and "No answer was kept" in status(app)
        assert not app.screen.query_one(
            "#ask-answer", Button
        ).disabled  # Can try again.

    asyncio.run(drive(app, steps))
    assert len(fake.sent) <= 1 and answers_saved(root) == []


def test_an_answer_outside_the_contract_is_not_kept(app):
    app, root, _, fake = app
    (fake.folder / "answer.json").write_text(json.dumps({"answer": "free text"}))

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        assert "did not follow the expected format" in status(app)
        assert isinstance(app.screen, AskScreen)

    asyncio.run(drive(app, steps))
    assert len(fake.sent) == 1 and answers_saved(root) == []


def test_cancel_stops_the_request_and_keeps_nothing(app):
    app, root, _, fake = app
    fake.mode("slow")

    async def steps(app, pilot):
        await ask(app, pilot)
        dialog = await review(app, pilot)
        dialog.query_one("#ask-send", Button).press()
        await pilot.pause(0.5)
        screen = app.screen
        assert screen.sending is not None and "Asking Codex" in status(app)
        assert screen.query_one("#evidence-back", Button).disabled
        await pilot.press("escape")  # Esc stops; it doesn't leave.
        for _ in range(100):
            await pilot.pause(0.05)
            if screen.sending is None:
                break
        await settle(app, pilot)
        assert isinstance(app.screen, AskScreen)
        assert "Canceled. No answer was kept." in status(app)

    asyncio.run(drive(app, steps))
    assert len(fake.sent) <= 1 and answers_saved(root) == []


def test_without_an_engine_evidence_works_and_nothing_is_chosen(
    library, fake, tmp_path, monkeypatch
):
    root, _ = library
    app = make_app(root, tmp_path, monkeypatch, runtime=None)

    async def steps(app, pilot):
        await ask(app, pilot)
        assert app.screen.found.passages
        await pilot.press("g")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        assert "not set up" in str(app.screen.query_one(".title").render())
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)

    asyncio.run(drive(app, steps))
    assert fake.calls == [] and answers_saved(root) == []
    assert config.load(tmp_path / "config.toml").runtime is None


# The answer reader.


def lines(app):
    listing = app.screen.query_one("#answer-lines", OptionList)
    return [
        str(listing.get_option_at_index(i).prompt) for i in range(listing.option_count)
    ]


def highlighted(app):
    listing = app.screen.query_one("#answer-lines", OptionList)
    return str(listing.get_option_at_index(listing.highlighted).prompt)


def test_the_reader_separates_kinds_and_moves_between_citations(app):
    app, _root, _ids, fake = app
    raw = answer(
        summary=[claim("BM25 is a lexical baseline.", ["E1"])],
        points=[
            claim("It is cheap, so it is a good first stage.", [], "inference"),
            claim("Everyone agrees on this.", ["E99"]),
        ],
        gaps=["Nothing about dense retrieval."],
    )
    (fake.folder / "answer.json").write_text(json.dumps(raw))

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        reader = app.screen
        assert isinstance(reader, AnswerReader)
        text = "\n".join(lines(app))
        for expected in (
            "Summary",
            "Stated in the passages",
            "Inference, not stated",
            "Not covered by the evidence",
            "Nothing about dense retrieval.",
            "Unverified: references don't hold",
            "not provided: E99",
            "All evidence sent",
        ):
            assert expected in text
        # The unverified statement is listed apart, not among the points.
        assert text.index("Everyone agrees") > text.index("Unverified: references")
        head = str(reader.query_one("#answer-head Static").render())
        assert "not checked for meaning" in head and "Unverified" in head
        # Tab and arrows move only between citations.
        listing = reader.query_one("#answer-lines", OptionList)
        first = listing.highlighted
        assert highlighted(app).strip().startswith("[E1]")
        await pilot.press("tab")
        second = listing.highlighted
        assert second > first and highlighted(app).strip().startswith("[E")
        # Only citations are reachable: everything between is skipped.
        assert all(
            listing.get_option_at_index(i).disabled for i in range(first + 1, second)
        )
        await pilot.press("shift+tab")
        assert listing.highlighted == first
        await pilot.press("down")
        assert listing.highlighted == second

    asyncio.run(drive(app, steps))


def test_opening_citations_and_returning_to_the_same_one(app):
    app, _root, _ids, _fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        reader = app.screen
        cites = reader.cites
        listing = reader.query_one("#answer-lines", OptionList)
        note_option = next(
            i
            for i in range(listing.option_count)
            if listing.get_option_at_index(i).id in cites
            and reader.saved.packet.item(
                cites[listing.get_option_at_index(i).id]
            ).from_note
        )
        listing.highlighted = note_option
        await pilot.press("enter")
        await settle(app, pilot)
        assert isinstance(app.screen, NoteReader)
        note_screen = app.screen
        item = reader.saved.packet.item(
            cites[listing.get_option_at_index(note_option).id]
        )
        assert (
            note_screen.section == item.ref.section and note_screen.ordinal is not None
        )
        await pilot.pause(0.2)
        assert note_screen.shown is not None
        assert item.text.split()[0] in str(
            note_screen.shown.source
            if hasattr(note_screen.shown, "source")
            else note_screen.shown
        )
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is reader and listing.highlighted == note_option
        transcript_option = next(
            i
            for i in range(listing.option_count)
            if listing.get_option_at_index(i).id in cites
            and not reader.saved.packet.item(
                cites[listing.get_option_at_index(i).id]
            ).from_note
        )
        listing.highlighted = transcript_option
        await pilot.press("enter")
        await settle(app, pilot)
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is reader and listing.highlighted == transcript_option

    asyncio.run(drive(app, steps))


def test_the_single_source_notice_is_shown(app):
    app, _, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        packet_ids = {}
        screen = app.screen
        for n, passage in enumerate(screen.included, 1):
            packet_ids.setdefault(passage.source_id, []).append(f"E{n}")
        same = next(v for v in packet_ids.values() if len(v) >= 2)
        raw = answer(summary=[claim("A.", [same[0]])], points=[claim("B.", [same[1]])])
        (fake.folder / "answer.json").write_text(json.dumps(raw))
        await send(app, pilot)
        head = str(app.screen.query_one("#answer-head Static").render())
        assert "relies on one source" in head

    asyncio.run(drive(app, steps))


# Saved answers: reopen and delete without any model call.


def save_one(root, raw=None):
    from knowquarry import search
    from knowquarry.evidence import gather

    index = search.Index(root)
    found = gather(index, ("bm25",))
    index.close()
    packet = answers.pack(root, QUESTION, found.passages)
    return answers.save(
        root, packet, raw or answer(), engine="codex", model=MODEL, effort=None
    )


def test_saved_answers_reopen_with_stale_marks_and_no_engine(
    app, monkeypatch, tmp_path
):
    app, root, ids, fake = app
    answer_id = save_one(root)
    (tmp_path / "re").mkdir()
    note(
        root, ids["a"], [("Concepts", "A rewritten note about BM25.")], tmp_path / "re"
    )
    shutil.rmtree(root / "sources" / "local" / ids["c"][6:])
    monkeypatch.setattr(codex, "run_task", never)
    monkeypatch.setattr(codex, "call", never)

    async def steps(app, pilot):
        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#evidence-passages").focus()
        await pilot.press("v")
        await settle(app, pilot)
        assert isinstance(app.screen, SavedAnswers)
        assert "1 saved answer" in status(app, "#saved-status")
        await pilot.press("enter")
        await settle(app, pilot)
        reader = app.screen
        assert isinstance(reader, AnswerReader) and reader.saved.id == answer_id
        text = "\n".join(lines(app))
        assert (
            "changed since this answer" in text and "no longer in your library" in text
        )
        head = str(reader.query_one("#answer-head Static").render())
        assert "changed or are gone" in head
        # A missing passage is not opened, and nothing else is.
        listing = reader.query_one("#answer-lines", OptionList)
        gone = next(
            i
            for i in range(listing.option_count)
            if "no longer in your library" in str(listing.get_option_at_index(i).prompt)
        )
        listing.highlighted = gone
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is reader and "no longer in your library" in status(
            app, "#answer-status"
        )

    asyncio.run(drive(app, steps))
    assert fake.calls == []


def test_deleting_a_saved_answer_asks_first(app):
    app, root, _, fake = app
    keep, gone = save_one(root), save_one(root)

    async def steps(app, pilot):
        app.push_screen(SavedAnswers(root))
        await settle(app, pilot)
        screen = app.screen
        listing = screen.query_one("#saved-list", OptionList)
        listing.highlighted = [x.id for x in screen.listed].index(gone)
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        await pilot.press("escape")  # Keep.
        await pilot.pause()
        assert len(answers_saved(root)) == 2
        await pilot.press("d")
        await pilot.pause()
        app.screen.query_one("#ask-delete", Button).press()
        await settle(app, pilot)
        assert [x.id for x in screen.listed] == [keep]

    asyncio.run(drive(app, steps))
    assert [p.stem for p in answers_saved(root)] == [keep] and fake.calls == []


def test_damaged_saved_answers_are_reported_not_listed(app):
    app, root, _, _ = app
    save_one(root)
    (root / ".knowquarry" / "answers" / "20261201T000000Z-00000000.json").write_text(
        "{"
    )

    async def steps(app, pilot):
        app.push_screen(SavedAnswers(root))
        await settle(app, pilot)
        assert "1 saved answer" in status(app, "#saved-status")
        assert "1 could not be read" in status(app, "#saved-status")

    asyncio.run(drive(app, steps))


# Entry points and layout.


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_ask_is_reachable_and_fits(app, size):
    app, *_ = app

    async def steps(app, pilot):
        assert isinstance(app.screen, DashboardScreen)
        for button in app.screen.query("#dashboard-actions Button"):
            assert 0 < button.region.width and button.region.right <= size[0], button.id
        button = app.screen.query_one("#dashboard-ask", Button)
        button.press()
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        await pilot.press("escape")
        await pilot.press("l")
        await settle(app, pilot)
        app.screen.query_one("DataTable").focus()
        await pilot.press("a")
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        await ask_again(app, pilot)
        for name in (
            "#evidence-back",
            "#evidence-open",
            "#evidence-toggle",
            "#ask-answer",
            "#ask-saved",
        ):
            region = app.screen.query_one(name, Button).region
            assert 0 < region.width and region.right <= size[0], name
        await review(app, pilot)
        for name in ("#ask-cancel-review", "#ask-send"):
            region = app.screen.query_one(name, Button).region
            assert 0 < region.width and region.right <= size[0], name
        app.screen.query_one("#ask-send", Button).press()
        for _ in range(100):
            await pilot.pause(0.05)
            if isinstance(app.screen, AnswerReader):
                break
        await settle(app, pilot)
        for name in ("#answer-back", "#answer-open", "#answer-delete"):
            region = app.screen.query_one(name, Button).region
            assert 0 < region.width and region.right <= size[0], name
        assert app.screen.query_one("#answer-lines").region.height >= 3

    asyncio.run(drive(app, steps, size=size))


async def ask_again(app, pilot):
    control = app.screen.query_one("#evidence-question", Input)
    control.focus()
    control.value = QUESTION
    await pilot.press("enter")
    await settle(app, pilot)
    app.screen.query_one("#evidence-passages").focus()


def test_the_command_palette_offers_ask(app):
    app, *_ = app

    async def steps(app, pilot):
        titles = [c.title for c in app.get_system_commands(app.screen)]
        assert "Ask your library" in titles

    asyncio.run(drive(app, steps))


def test_insufficient_evidence_is_not_shown_as_an_answer(app):
    app, _root, _, fake = app
    raw = {
        "status": "insufficient",
        "summary": [],
        "points": [],
        "conflicts": [],
        "gaps": ["The passages don't say when BM25 was introduced."],
    }
    (fake.folder / "answer.json").write_text(json.dumps(raw))

    async def steps(app, pilot):
        await ask(app, pilot, "When was BM25 introduced?")
        await send(app, pilot)
        head = str(app.screen.query_one("#answer-head Static").render())
        assert "Not enough evidence to answer" in head and "Answered" not in head
        text = "\n".join(lines(app))
        assert "Summary" not in text and "when BM25 was introduced" in text

    asyncio.run(drive(app, steps))
