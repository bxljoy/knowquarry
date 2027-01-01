"""Ask (XIA-102): one reviewed send, the answer reader, citations and saved answers.

Synthetic evidence and fake Codex / fake Claude Code only. Nothing here calls a model
or opens the maintainer's workspace.
"""

import asyncio
import json
import os
import shutil
import threading

import pytest
from fake_claude import FakeClaude
from fake_codex import FakeCodex
from test_answers import INJECTION, OPUS, answer, claim
from test_evidence import note, store
from test_ui import drive, never, probes
from textual.containers import VerticalScroll
from textual.widgets import Button, Collapsible, Input, OptionList, Select, Static

from knowquarry import (
    analysis,
    answers,
    batch,
    claude_plan,
    codex,
    config,
    engines,
    runtime,
    services,
)
from knowquarry.archive import Failure
from knowquarry.ask_ui import (
    AnswerReader,
    AskScreen,
    CiteChip,
    ConfirmAsk,
    EvidenceDetailsScreen,
    SavedAnswers,
)
from knowquarry.batch_ui import Ask as Choose
from knowquarry.library_filter import LibraryFilter, Notes
from knowquarry.library_ui import LibraryScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.runtime import ErrorCode
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import DashboardScreen, KnowQuarryApp, Probes, SetupScreen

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


@pytest.fixture
def both_fakes(tmp_path, monkeypatch):
    codex_fake = FakeCodex(tmp_path / "codex-bin")
    claude_fake = FakeClaude(tmp_path / "claude-bin")
    monkeypatch.setenv(
        "PATH",
        os.pathsep.join(
            [str(codex_fake.folder), str(claude_fake.folder), "/usr/bin", "/bin"]
        ),
    )
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fixture-never-send")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fixture-never-send")
    (codex_fake.folder / "answer.json").write_text(json.dumps(answer()))
    claude_fake.set(answer=answer())
    return codex_fake, claude_fake


def dual_probes():
    base, _ = probes()
    return Probes(
        checks=base.checks,
        models=base.models,
        efforts=lambda provider, _model: (
            ("low", "medium", "high")
            if provider == "claude-plan"
            else ("low", "medium")
        ),
        readiness=lambda _provider: engines.Readiness(True, "Ready."),
        sign_in=base.sign_in,
        youtube=base.youtube,
        install_plan=base.install_plan,
        install_run=never,
        install_verify=never,
    )


def make_app(
    root,
    tmp_path,
    monkeypatch,
    runtime_name="codex",
    model=MODEL,
    timeout_seconds=10,
    custom_probes=None,
    allow_analyze=False,
):
    location = tmp_path / "config.toml"
    config.save(
        config.Config(
            workspace=root,
            runtime=runtime_name,
            model=model if runtime_name else None,
            timeout_seconds=timeout_seconds,
        ),
        location,
    )
    if not allow_analyze:
        monkeypatch.setattr(services, "analyze_source", never)
        monkeypatch.setattr(codex, "analyze", never)
        monkeypatch.setattr(claude_plan, "analyze", never)
    return KnowQuarryApp(config_path=location, probes=custom_probes or probes()[0])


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
    for _ in range(30):  # The engine check runs in the background.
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


def reader_text(screen):
    return "\n".join(str(s.render()) for s in screen.query("#answer-body Static"))


# Review and send.


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_review_then_cancel_sends_nothing(app, size):
    app, root, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        dialog = await review(app, pilot)
        assert str(dialog.query_one("#ask-title").render()) == "Generate an answer?"
        assert str(dialog.query_one("#ask-send", Button).label) == "Generate answer"
        details = status(app, "#ask-details")
        assert f"Question: {QUESTION}" in details
        assert "passages from 3 sources" in details and "without a note" in details
        assert f"Request size: {dialog.reviewed.size:,} bytes" in details
        assert "OpenAI via Codex" in details
        # Duplicated model/effort lines are removed from #ask-details; AnalysisChoice holds them.
        assert "Requested model:" not in details and "Requested effort:" not in details
        assert dialog.choice.model == MODEL
        # Actual selected source titles and kinds are visible outside raw JSON.
        sources_block = dialog.query_one("#ask-sources", Collapsible)
        assert not sources_block.collapsed
        sources_text = status(app, "#ask-sources-list")
        assert "Retrieval basics" in sources_text and "Learning note" in sources_text
        assert "Raw interview" in sources_text and "Transcript, no note" in sources_text
        assert "not checked for meaning" in status(app, "#ask-disclosure")
        sent = status(app, "#ask-sent")
        assert dialog.reviewed.payload.decode() in sent and "untrusted" in sent
        # Lock is NOT held while waiting for user confirmation.
        with runtime.exclusive_run(root, "Check"):
            pass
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
    (run_file,) = (root / ".knowquarry" / "codex").glob("run-*/run.json")
    assert json.loads(run_file.read_text())["state"] == "published"


def test_fake_claude_end_to_end_through_ask_ui(
    library, both_fakes, tmp_path, monkeypatch
):
    root, _ = library
    codex_fake, claude_fake = both_fakes
    app = make_app(
        root,
        tmp_path,
        monkeypatch,
        runtime_name="claude-plan",
        model=OPUS,
        custom_probes=dual_probes(),
    )

    async def steps(app, pilot):
        await ask(app, pilot)
        reviewed = await send(app, pilot)
        assert reviewed.settings.provider == "claude-plan"
        assert isinstance(app.screen, AnswerReader)
        assert app.screen.saved.id is not None
        assert app.screen.saved.engine == "claude-plan"

    asyncio.run(drive(app, steps))
    assert codex_fake.sent == []
    (call,) = claude_fake.sent
    assert "--restricted" in call["args"] and "--safe-mode" in call["args"]
    assert "ANTHROPIC_API_KEY" not in call["env"]
    (saved,) = answers_saved(root)
    assert json.loads(saved.read_text())["engine"] == "claude-plan"
    (run_file,) = (root / ".knowquarry" / "claude-plan").glob("run-*/run.json")
    run_data = json.loads(run_file.read_text())
    assert run_data["state"] == "published" and run_data["task"] == "ask"


@pytest.mark.parametrize(
    ("default_engine", "default_model", "override_engine", "expected_label"),
    [
        ("codex", MODEL, "claude-plan", "Asking Claude Code"),
        ("claude-plan", OPUS, "codex", "Asking Codex"),
    ],
)
def test_per_operation_engine_override_updates_progress_and_keeps_saved_default(
    library,
    both_fakes,
    tmp_path,
    monkeypatch,
    default_engine,
    default_model,
    override_engine,
    expected_label,
):
    root, _ = library
    codex_fake, claude_fake = both_fakes
    # Slow down the overridden provider briefly so progress line is observable.
    if override_engine == "claude-plan":
        claude_fake.set(seconds=0.4)
    else:
        codex_fake.mode("ok")
    app = make_app(
        root,
        tmp_path,
        monkeypatch,
        runtime_name=default_engine,
        model=default_model,
        custom_probes=dual_probes(),
    )

    seen_progress = []

    async def steps(app, pilot):
        await ask(app, pilot)
        dialog = await review(app, pilot)
        assert dialog.choice.engine == default_engine
        dialog.query_one("#analysis-engine", Select).value = override_engine
        for _ in range(40):
            await pilot.pause(0.05)
            await dialog.workers.wait_for_complete()
            if (
                dialog.reviewed is not None
                and dialog.reviewed.settings.provider == override_engine
                and not dialog.query_one("#ask-send", Button).disabled
            ):
                break
        assert dialog.reviewed is not None
        assert dialog.reviewed.settings.provider == override_engine
        ask_screen = app.screen_stack[-2]
        orig_show = ask_screen.show_sending

        def capture_progress():
            orig_show()
            seen_progress.append(
                str(ask_screen.query_one("#evidence-status", Static).render())
            )

        monkeypatch.setattr(ask_screen, "show_sending", capture_progress)
        dialog.query_one("#ask-send", Button).press()
        for _ in range(100):
            await pilot.pause(0.05)
            if isinstance(app.screen, AnswerReader):
                break
        await settle(app, pilot)
        assert isinstance(app.screen, AnswerReader)
        assert app.screen.saved.engine == override_engine

    asyncio.run(drive(app, steps))
    assert any(expected_label in line for line in seen_progress), seen_progress
    if override_engine == "claude-plan":
        assert len(claude_fake.sent) == 1 and codex_fake.sent == []
    else:
        assert len(codex_fake.sent) == 1 and claude_fake.sent == []
    # Saved config default was NOT changed by per-operation override.
    assert config.load(tmp_path / "config.toml").runtime == default_engine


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


def test_timeout_stops_once_records_run_and_releases_lock(
    library, fake, tmp_path, monkeypatch
):
    root, _ = library
    fake.mode("slow")
    app = make_app(root, tmp_path, monkeypatch, timeout_seconds=1)

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        assert isinstance(app.screen, AskScreen)
        assert "timeout" in status(app) and "No answer was kept" in status(app)
        assert not app.screen.query_one("#ask-answer", Button).disabled

    asyncio.run(drive(app, steps))
    assert len(fake.sent) == 1 and answers_saved(root) == []
    (run_file,) = (root / ".knowquarry" / "codex").glob("run-*/run.json")
    assert json.loads(run_file.read_text())["state"] == ErrorCode.TIMEOUT
    with runtime.exclusive_run(root, "After"):
        pass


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
    (run_file,) = (root / ".knowquarry" / "codex").glob("run-*/run.json")
    record = json.loads(run_file.read_text())
    assert record["state"] == "rejected"
    assert record["reason"] == "The answer does not have the expected fields."


def test_busy_workspace_blocks_ask_with_zero_calls(app):
    app, root, _, fake = app

    async def steps(app, pilot):
        await ask(app, pilot)
        with runtime.exclusive_run(root, "Batch"):
            await send(app, pilot)
        assert isinstance(app.screen, AskScreen)
        text = status(app)
        assert "already running" in text and "No answer was kept" in text
        # Plain-language busy message, no raw provider [busy] error code (N1).
        assert "[busy]" not in text and "Codex [" not in text

    asyncio.run(drive(app, steps))
    assert fake.calls == [] and answers_saved(root) == []
    assert not list((root / ".knowquarry").glob("codex/run-*/run.json"))


def test_real_batch_blocks_ask_during_and_between_items_then_allows_ask(
    library, fake, tmp_path, monkeypatch
):
    """B1: genuine batch in app; Find evidence works, Ask refuses before review during
    item 1 and in the exact inter-item gap, never pauses the batch, then succeeds after."""
    root, _ = library
    t1 = store(root, "Batch Talk One", ["Batch content one."], video="bui1")
    t2 = store(root, "Batch Talk Two", ["Batch content two."], video="bui2")
    # Remove answer.json while batch runs so FakeCodex returns valid notes for batch items.
    (fake.folder / "answer.json").unlink()
    batch_settings = services.AnalysisSettings(
        "codex", MODEL, None, "general", "source", 10
    )
    batch_reviewed = batch.review(root, [t1, t2], batch_settings)
    assert len(batch_reviewed.send) == 2

    item1_running = threading.Event()
    release_item1 = threading.Event()
    between_items = threading.Event()
    release_between = threading.Event()
    real_run = batch.run

    def synced_run(workspace, reviewed, *, progress=None, **kwargs):
        def wrapped_progress(snapshot):
            if progress is not None:
                progress(snapshot)
            states = [item.state for item in snapshot.items]
            if (
                states == [batch.ItemState.RUNNING, batch.ItemState.PENDING]
                and not item1_running.is_set()
            ):
                item1_running.set()
                release_item1.wait(timeout=15)
            elif (
                states == [batch.ItemState.COMPLETED, batch.ItemState.PENDING]
                and not between_items.is_set()
            ):
                between_items.set()
                release_between.wait(timeout=15)

        return real_run(workspace, reviewed, progress=wrapped_progress, **kwargs)

    monkeypatch.setattr(batch, "run", synced_run)
    app = make_app(root, tmp_path, monkeypatch, allow_analyze=True)

    async def steps(app, pilot):
        try:
            app.start_batch(root, batch_reviewed)
            for _ in range(100):
                if item1_running.is_set():
                    break
                await pilot.pause(0.05)
            assert item1_running.is_set() and app.batch_running

            # Local Find Evidence still works during an active batch.
            await pilot.press("a")
            await pilot.pause()
            assert isinstance(app.screen, AskScreen)
            control = app.screen.query_one("#evidence-question", Input)
            control.focus()
            control.value = QUESTION
            await pilot.press("enter")
            for _ in range(100):
                if app.screen.found is not None:
                    break
                await pilot.pause(0.05)
            assert app.screen.found and app.screen.found.passages
            app.screen.query_one("#evidence-passages").focus()

            # 1. During item 1: Answer with AI refuses before opening ConfirmAsk.
            await pilot.press("g")
            await pilot.pause()
            assert isinstance(app.screen, AskScreen)
            assert "batch analysis is running" in status(app).lower()
            assert "Nothing was sent." in status(app)

            # 2. Release item 1 and hold deterministically in the exact inter-item gap.
            release_item1.set()
            for _ in range(100):
                if between_items.is_set():
                    break
                await pilot.pause(0.05)
            assert between_items.is_set() and app.batch_running
            await pilot.press("g")
            await pilot.pause()
            assert isinstance(app.screen, AskScreen)
            assert "Nothing was sent." in status(app)

            # Release gap and let the batch complete without pausing or reconfirming.
            release_between.set()
            for _ in range(100):
                if not app.batch_running:
                    break
                await pilot.pause(0.05)
            assert not app.batch_running
            assert app.batch_session.batch.state is batch.BatchState.COMPLETED
            assert [i.state for i in app.batch_session.batch.items] == [
                batch.ItemState.COMPLETED,
                batch.ItemState.COMPLETED,
            ]
            # Zero Ask calls were made during the batch.
            assert [c for c in fake.sent if "question" in json.loads(c["stdin"])] == []

            # 3. After batch completes, normal Ask can be reviewed and sent once.
            (fake.folder / "answer.json").write_text(json.dumps(answer()))
            await send(app, pilot)
            assert isinstance(app.screen, AnswerReader)
            assert app.screen.saved.id is not None
        finally:
            release_item1.set()
            release_between.set()

    asyncio.run(drive(app, steps))
    ask_calls = [c for c in fake.sent if "question" in json.loads(c["stdin"])]
    assert len(ask_calls) == 1 and len(answers_saved(root)) == 1


def test_batch_started_after_ask_review_blocks_dispatch_without_pausing_batch(
    library, fake, tmp_path, monkeypatch
):
    """B1 race: batch starts after Ask ConfirmAsk opened, before user confirms."""
    root, _ = library
    t1 = store(root, "Race Talk One", ["Race content one."], video="race1")
    t2 = store(root, "Race Talk Two", ["Race content two."], video="race2")
    (fake.folder / "answer.json").unlink()
    batch_settings = services.AnalysisSettings(
        "codex", MODEL, None, "general", "source", 10
    )
    batch_reviewed = batch.review(root, [t1, t2], batch_settings)

    item1_running = threading.Event()
    release_item1 = threading.Event()
    real_run = batch.run

    def synced_run(workspace, reviewed, *, progress=None, **kwargs):
        def wrapped_progress(snapshot):
            if progress is not None:
                progress(snapshot)
            if (
                snapshot.items[0].state is batch.ItemState.RUNNING
                and not item1_running.is_set()
            ):
                item1_running.set()
                release_item1.wait(timeout=15)

        return real_run(workspace, reviewed, progress=wrapped_progress, **kwargs)

    monkeypatch.setattr(batch, "run", synced_run)
    app = make_app(root, tmp_path, monkeypatch, allow_analyze=True)

    async def steps(app, pilot):
        try:
            await ask(app, pilot)
            dialog = await review(app, pilot)
            assert not dialog.query_one("#ask-send", Button).disabled
            # Batch starts after ConfirmAsk was opened.
            app.start_batch(root, batch_reviewed)
            for _ in range(100):
                if item1_running.is_set():
                    break
                await pilot.pause(0.05)
            assert app.batch_running
            dialog.query_one("#ask-send", Button).press()
            await pilot.pause()
            assert isinstance(app.screen, AskScreen)
            assert app.screen.sending is None
            assert "Nothing was sent." in status(app)
            release_item1.set()
            for _ in range(100):
                if not app.batch_running:
                    break
                await pilot.pause(0.05)
            assert app.batch_session.batch.state is batch.BatchState.COMPLETED
            assert [i.state for i in app.batch_session.batch.items] == [
                batch.ItemState.COMPLETED,
                batch.ItemState.COMPLETED,
            ]
        finally:
            release_item1.set()

    asyncio.run(drive(app, steps))
    ask_calls = [c for c in fake.sent if "question" in json.loads(c["stdin"])]
    assert ask_calls == [] and answers_saved(root) == []


def test_cancel_and_inflight_actions_are_guarded_and_restore_state(app):
    app, root, ids, fake = app
    fake.mode("slow")

    async def steps(app, pilot):
        await ask(app, pilot)
        screen = app.screen
        included_before = screen.included
        dialog = await review(app, pilot)
        dialog.query_one("#ask-send", Button).press()
        await pilot.pause(0.4)
        assert screen.sending is not None
        progress_text = status(app)
        assert "Asking Codex" in progress_text and MODEL in progress_text
        assert screen.query_one("#evidence-back", Button).disabled
        # Another remote analysis on this workspace is blocked while Ask runs.
        with pytest.raises(Failure) as exc:
            analysis.analyze(
                root,
                services.AnalysisSettings(
                    "codex", MODEL, None, "general", "source", 10
                ).request(ids["c"]),
            )
        assert getattr(exc.value, "code", None) == ErrorCode.BUSY
        # All inherited/screen actions must be no-ops while sending.
        screen.action_toggle()
        screen.action_question()
        screen.open_passage()
        screen.action_saved()
        screen.action_answer()
        screen.ask()
        screen.ask_terms()
        await pilot.pause()
        assert screen.excluded == set()
        assert screen.included == included_before
        assert app.screen is screen
        assert "Asking Codex" in status(app)
        assert screen.query_one("#evidence-open", Button).disabled
        assert screen.query_one("#evidence-toggle", Button).disabled
        assert screen.query_one("#ask-saved", Button).disabled
        # N3: command palette omits Ask and direct action_ask refuses a second AskScreen.
        assert "Ask your library" not in [
            c.title for c in app.get_system_commands(app.screen)
        ]
        app.action_ask()
        await pilot.pause()
        assert sum(isinstance(s, AskScreen) for s in app.screen_stack) == 1
        # Esc cancels in-flight request without leaving the screen.
        await pilot.press("escape")
        for _ in range(100):
            await pilot.pause(0.05)
            if screen.sending is None:
                break
        await settle(app, pilot)
        assert isinstance(app.screen, AskScreen)
        assert "Canceled. No answer was kept." in status(app)
        assert "Ask your library" in [
            c.title for c in app.get_system_commands(app.screen)
        ]
        assert not screen.query_one("#evidence-back", Button).disabled
        assert not screen.query_one("#evidence-open", Button).disabled
        assert not screen.query_one("#evidence-toggle", Button).disabled
        assert not screen.query_one("#ask-answer", Button).disabled
        assert not screen.query_one("#ask-saved", Button).disabled

    asyncio.run(drive(app, steps))
    assert len(fake.sent) <= 1 and answers_saved(root) == []
    with runtime.exclusive_run(root, "After"):
        pass


def test_without_an_engine_evidence_works_and_nothing_is_chosen(
    library, fake, tmp_path, monkeypatch
):
    root, _ = library
    app = make_app(root, tmp_path, monkeypatch, runtime_name=None)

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


@pytest.mark.parametrize("via_library", [False, True])
@pytest.mark.parametrize("save_settings", [False, True])
def test_no_engine_open_settings_keeps_clean_screen_stack(
    library, fake, tmp_path, monkeypatch, via_library, save_settings
):
    root, _ = library
    app = make_app(root, tmp_path, monkeypatch, runtime_name=None)

    refreshed = []

    async def steps(app, pilot):
        dashboard = app.screen
        orig_refresh = dashboard.refresh_summary

        def track_refresh():
            refreshed.append(True)
            return orig_refresh()

        monkeypatch.setattr(dashboard, "refresh_summary", track_refresh)
        if via_library:
            await pilot.press("l")
            await settle(app, pilot)
            assert isinstance(app.screen, LibraryScreen)
            app.screen.query_one("#library-ask", Button).press()
            await pilot.pause()
        else:
            await pilot.press("a")
            await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        control = app.screen.query_one("#evidence-question", Input)
        control.focus()
        control.value = QUESTION
        await pilot.press("enter")
        await settle(app, pilot)
        app.screen.query_one("#evidence-passages").focus()
        await pilot.press("g")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        app.screen.query_one("#ask-settings", Button).press()
        await settle(app, pilot)
        assert isinstance(app.screen, SetupScreen)
        # N2: unwinding Library refreshed the Dashboard summary before opening Settings.
        if via_library:
            assert refreshed
        # SetupScreen must sit directly above the single DashboardScreen, never LibraryScreen.
        assert isinstance(app.screen_stack[-2], DashboardScreen)
        assert not any(isinstance(s, LibraryScreen) for s in app.screen_stack)
        if save_settings:
            app.screen.leave()
        else:
            await pilot.press("escape")
        await settle(app, pilot)
        assert isinstance(app.screen, DashboardScreen)
        dashboards = [s for s in app.screen_stack if isinstance(s, DashboardScreen)]
        assert len(dashboards) == 1
        assert not any(isinstance(s, LibraryScreen) for s in app.screen_stack)

    asyncio.run(drive(app, steps))
    assert fake.calls == [] and answers_saved(root) == []


def test_symlinked_workspace_is_rejected_across_ask_screens(
    library, fake, tmp_path, monkeypatch
):
    root, _ = library
    save_one(root)
    link = tmp_path / "ws-link"
    link.symlink_to(root)
    app = make_app(root, tmp_path, monkeypatch)

    async def steps(app, pilot):
        # L1: AskScreen.pack rejects a symlinked workspace before ConfirmAsk opens.
        await ask(app, pilot)
        screen = app.screen
        assert isinstance(screen, AskScreen) and screen.included
        screen.workspace = link
        await pilot.press("g")
        await settle(app, pilot)
        assert app.screen is screen and not isinstance(app.screen, ConfirmAsk)
        assert "Unsafe workspace path" in status(app)
        await pilot.press("escape")
        await pilot.pause()

        # SavedAnswers rejects symlinked workspace.
        app.push_screen(SavedAnswers(link))
        await settle(app, pilot)
        assert "Unsafe workspace path" in status(app, "#saved-status")
        await pilot.press("escape")
        await pilot.pause()

        # AnswerReader rejects opening a citation in a symlinked workspace.
        saved_id_val = answers.recent(root)[0][0].id
        saved_obj = answers.read(root, saved_id_val)
        fresh = {i.id: answers.Freshness.CURRENT for i in saved_obj.packet.items}
        app.push_screen(AnswerReader(link, saved_obj, fresh))
        await settle(app, pilot)
        app.screen.open_cite()
        await pilot.pause()
        assert "Unsafe workspace path" in status(app, "#answer-status")
        assert isinstance(app.screen, AnswerReader)

    asyncio.run(drive(app, steps))
    assert fake.calls == []


# The answer reader: reading first, compact citations, evidence on demand.


def test_the_reader_prioritizes_readable_text_compact_citations_and_details_on_demand(
    app,
):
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
        # Readable answer text is rendered as normal non-disabled Statics, not disabled Options.
        claim_statics = list(reader.query(".claim-text"))
        assert claim_statics and all(not w.disabled for w in claim_statics)
        body_text = reader_text(reader)
        for expected in (
            "Summary",
            "BM25 is a lexical baseline.",
            "From passages",
            "Inference — not stated by the sources",
            "Not covered by the evidence",
            "Nothing about dense retrieval.",
            "Unverified: problems with citations",
            "not provided: E99",
            "not meaning",
        ):
            assert expected in body_text
        # Compact citations: full titles are NOT repeated inside the reading body under claims.
        e1_title = reader.saved.packet.item("E1").title
        assert e1_title not in body_text
        assert "Retrieval basics" not in body_text
        assert "Ranking talk" not in body_text
        # Unverified statement is separated below the Unverified heading.
        assert body_text.index("Everyone agrees") > body_text.index(
            "Unverified: problems"
        )
        # Compact chip shows [E1], and live detail bar reveals full title/origin on demand.
        chips = list(reader.query(CiteChip))
        assert [str(c.render()) for c in chips] == ["[E1]"]
        assert e1_title in status(app, "#answer-cite-info")
        # Independent scrolling and non-trapping Tab across body -> chip -> buttons.
        assert reader.focused is reader.query_one("#answer-body")
        await pilot.press("tab")
        assert reader.focused is chips[0]
        await pilot.press("tab")
        assert isinstance(reader.focused, Button)
        # On-demand Evidence details modal shows full DISCLOSURE, titles and metadata without AI.
        await pilot.press("i")
        await settle(app, pilot)
        assert isinstance(app.screen, EvidenceDetailsScreen)
        assert "not checked for meaning" in status(app, "#details-disclosure")
        details_list = app.screen.query_one("#details-list", OptionList)
        all_details = "\n".join(
            str(details_list.get_option_at_index(i).prompt)
            for i in range(details_list.option_count)
        )
        assert "Retrieval basics" in all_details and "Raw interview" in all_details
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is reader

    asyncio.run(drive(app, steps))


def test_opening_citations_restores_focus_and_scroll_position(app):
    app, _root, _ids, fake = app
    raw = answer(
        summary=[claim("BM25 is a lexical baseline.", ["E1"])],
        points=[
            claim("Term frequency drives BM25 scoring.", ["E2"]),
            claim("Extra context paragraph to make scrolling meaningful.", ["E3"]),
            claim("Interview notes also mention BM25.", ["E5"]),
        ],
    )
    (fake.folder / "answer.json").write_text(json.dumps(raw))

    async def steps(app, pilot):
        await ask(app, pilot)
        await send(app, pilot)
        reader = app.screen
        assert isinstance(reader, AnswerReader)
        chips = list(reader.query(CiteChip))
        assert len(chips) >= 3
        # Right / Left arrows jump directly between citation chips.
        await pilot.press("right")
        await pilot.pause()
        assert reader.focused is chips[0]
        await pilot.press("right")
        await pilot.pause()
        assert reader.focused is chips[1]
        await pilot.press("left")
        await pilot.pause()
        assert reader.focused is chips[0]

        note_chip = next(
            c for c in chips if reader.saved.packet.item(c.cite_id).from_note
        )
        transcript_chip = next(
            c for c in chips if not reader.saved.packet.item(c.cite_id).from_note
        )
        body = reader.query_one("#answer-body", VerticalScroll)
        note_chip.focus()
        note_chip.scroll_visible(animate=False)
        await pilot.pause()
        saved_y = round(body.scroll_target_y)
        await pilot.press("enter")
        await settle(app, pilot)
        assert isinstance(app.screen, NoteReader)
        note_screen = app.screen
        item = reader.saved.packet.item(note_chip.cite_id)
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
        assert app.screen is reader and reader.focused is note_chip
        assert round(body.scroll_y) == saved_y

        # Open transcript citation and return to the same focused chip and scroll offset.
        transcript_chip.focus()
        transcript_chip.scroll_visible(animate=False)
        await pilot.pause()
        saved_y2 = round(body.scroll_target_y)
        await pilot.press("enter")
        await settle(app, pilot)
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is reader and reader.focused is transcript_chip
        assert round(body.scroll_y) == saved_y2

    asyncio.run(drive(app, steps, size=(60, 20)))


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_reader_wraps_long_content_many_citations_and_notices_at_small_sizes(app, size):
    app, root, _, _ = app
    long_q = (
        "How do lexical retrieval baselines like BM25 compare with dense neural "
        "rankers across long multi-paragraph technical talks and interviews?"
    )
    from knowquarry import search
    from knowquarry.evidence import gather

    index = search.Index(root)
    found = gather(index, ("bm25",))
    index.close()
    packet = answers.pack(root, long_q, found.passages)
    all_ids = [i.id for i in packet.items]
    # Include many citations, stale/missing marks, unverified statement, single-source notice, and long prose.
    raw = answer(
        summary=[
            claim(
                "BM25 remains a strong lexical baseline even when paired with modern "
                "neural re-ranking pipelines across diverse corpora.",
                all_ids,
            )
        ],
        points=[
            claim(
                "A detailed explanation covering tokenization, inverse document "
                "frequency, length normalization, and practical latency trade-offs "
                "for local-first knowledge retrieval.",
                [all_ids[0]],
            ),
            claim("Second statement from same source only.", [all_ids[0]]),
            claim("Unsupported claim citing missing ID.", ["E99"]),
        ],
        gaps=["No benchmark numbers for multilingual dense encoders."],
    )
    answer_id = answers.save(
        root, packet, raw, engine="codex", model=MODEL, effort=None
    )
    saved_obj = answers.read(root, answer_id)
    fresh = {i.id: answers.Freshness.CURRENT for i in packet.items}
    fresh[all_ids[0]] = answers.Freshness.CHANGED

    async def steps(app, pilot):
        app.push_screen(AnswerReader(root, saved_obj, fresh))
        await settle(app, pilot)
        reader = app.screen
        body = reader.query_one("#answer-body", VerticalScroll)
        assert body.region.height >= 4
        # Question, notices and short disclosure are present and wrapped within viewport width.
        for selector in (
            "#answer-question",
            "#answer-meta",
            "#answer-notices",
            "#answer-disclosure",
        ):
            widget = reader.query_one(selector)
            assert widget.region.width <= size[0], selector
        notices_text = status(app, "#answer-notices")
        assert "changed or removed" in notices_text
        assert "Unverified" in notices_text
        assert "not meaning" in status(app, "#answer-disclosure")
        # Independent vertical scrolling works via keyboard without losing access to header.
        if body.max_scroll_y > 0:
            await pilot.press("pagedown")
            await pilot.pause()
            assert body.scroll_y > 0
            await pilot.press("home")
            await pilot.pause()
            assert body.scroll_y == 0
        # Every citation chip fits within viewport width (no horizontal clipping).
        for chip in reader.query(CiteChip):
            assert 0 < chip.region.width and chip.region.right <= size[0]
        # Every bottom button fits within viewport width.
        for name in (
            "#answer-back",
            "#answer-open",
            "#answer-evidence",
            "#answer-delete",
        ):
            region = reader.query_one(name, Button).region
            assert 0 < region.width and region.right <= size[0], name

    asyncio.run(drive(app, steps, size=size))


@pytest.mark.parametrize(
    ("said", "summary", "headline"),
    [
        ("answered", [claim("x", ["E1", "E99"])], "No verified answer"),
        ("partial", [claim("x", ["E99"])], "No verified answer"),
        ("insufficient", [claim("x", ["E99"])], "Not enough evidence"),
        ("answered", [], "No answer: it has no statements"),
        ("partial", [], "No answer: it has no statements"),
        ("insufficient", [], "Not enough evidence"),
        ("partial", [claim("x", ["E1"]), claim("y", ["E99"])], "Partly answered"),
    ],
)
def test_an_answer_with_nothing_verified_is_not_called_answered(
    app, said, summary, headline
):
    app, root, _, _ = app
    raw = answer(status=said, summary=summary, points=[], gaps=["Costs."])
    saved = answers.read(root, save_one(root, raw))
    fresh = {i.id: answers.Freshness.CURRENT for i in saved.packet.items}

    async def steps(app, pilot):
        app.push_screen(AnswerReader(root, saved, fresh))
        await settle(app, pilot)
        assert status(app, "#answer-meta").startswith(headline)

    asyncio.run(drive(app, steps))


def test_background_from_a_note_is_named_in_the_answer(app):
    app, root, _, _ = app
    path = root / ".knowquarry/answers" / f"{save_one(root)}.json"
    data = json.loads(path.read_text())
    first, *_, last = data["evidence"]
    assert first["ref"]["note"] and first["source_id"] != last["source_id"]
    first["ref"]["kind"] = "background"
    data["answer"] = answer(
        summary=[claim("Mixed.", [first["id"], last["id"]])],
        points=[claim("Alone.", [first["id"]])],
    )
    path.write_text(json.dumps(data))
    saved = answers.read(root, path.stem)
    fresh = {i.id: answers.Freshness.CURRENT for i in saved.packet.items}

    async def steps(app, pilot):
        app.push_screen(AnswerReader(root, saved, fresh))
        await settle(app, pilot)
        shown = reader_text(app.screen)
        line = f"Doesn't count as a source: {first['id']} (outside the source)"
        assert shown.count(line) == 2
        assert f"Unverified: {answers.NOT_STATED}" in shown
        assert "Answered from the evidence" in status(app, "#answer-meta")
        assert "outside the source" in status(app, "#answer-cite-info")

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
        assert "Only one source" in status(app, "#answer-notices")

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
    from knowquarry import search
    from knowquarry.evidence import gather

    index = search.Index(root)
    found = gather(index, ("bm25",))
    index.close()
    packet = answers.pack(root, QUESTION, found.passages)
    cite_a = next(i.id for i in packet.items if i.source_id == ids["a"])
    cite_c = next(i.id for i in packet.items if i.source_id == ids["c"])
    answer_id = answers.save(
        root,
        packet,
        answer(
            summary=[claim("BM25 is a lexical baseline.", [cite_a, cite_c])],
            points=[claim("Term frequency ranks passages.", [cite_a])],
        ),
        engine="codex",
        model=MODEL,
        effort=None,
    )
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
        chip_labels = [str(c.render()) for c in reader.query(CiteChip)]
        assert any("changed" in lbl for lbl in chip_labels)
        assert any("missing" in lbl for lbl in chip_labels)
        assert "changed or removed" in status(app, "#answer-notices")
        # A missing passage is not opened, and nothing else is.
        gone_chip = next(
            c for c in reader.query(CiteChip) if c.state is answers.Freshness.MISSING
        )
        gone_chip.focus()
        await pilot.pause()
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


def test_saved_answers_delete_failure_preserves_error_and_list(app, monkeypatch):
    app, root, _, fake = app
    first = save_one(root)

    def fail_delete(_root, _answer_id):
        raise Failure("Disk is read-only.")

    monkeypatch.setattr(answers, "delete", fail_delete)

    async def steps(app, pilot):
        app.push_screen(SavedAnswers(root))
        await settle(app, pilot)
        screen = app.screen
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        app.screen.query_one("#ask-delete", Button).press()
        await settle(app, pilot)
        assert app.screen is screen
        assert "Could not delete it: Disk is read-only." in status(app, "#saved-status")
        assert [x.id for x in screen.listed] == [first]

    asyncio.run(drive(app, steps))
    assert fake.calls == [] and len(answers_saved(root)) == 1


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


# Entry points, Library Ask button, whole-library scope notice, and layout.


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
        assert not app.screen.query("#ask-scope")
        await pilot.press("escape")
        await pilot.press("l")
        await settle(app, pilot)
        # Library Ask button exists and fits alongside Open note and Analyze with AI.
        for name in ("#library-open", "#library-analyze", "#library-ask"):
            btn = app.screen.query_one(name, Button)
            if btn.display:
                assert 0 < btn.region.width and btn.region.right <= size[0], name
        app.screen.query_one("#library-ask", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        await pilot.press("escape")
        await pilot.pause()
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
        for name in (
            "#answer-back",
            "#answer-open",
            "#answer-evidence",
            "#answer-delete",
        ):
            region = app.screen.query_one(name, Button).region
            assert 0 < region.width and region.right <= size[0], name
        assert app.screen.query_one("#answer-body").region.height >= 4

    asyncio.run(drive(app, steps, size=size))


def test_entering_ask_from_filtered_library_states_whole_library_scope(app):
    app, *_ = app

    async def steps(app, pilot):
        await pilot.press("l")
        await settle(app, pilot)
        lib = app.screen
        assert isinstance(lib, LibraryScreen)
        # Apply a Library filter (No note only).
        lib.filtered(LibraryFilter(notes=Notes.NONE))
        await pilot.pause()
        assert lib.filter.active
        lib.query_one("#library-ask", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, AskScreen)
        assert "whole library" in status(app, "#ask-scope")
        assert "Library filters are not applied" in status(app, "#ask-scope")
        # Scope notice stays visible even after finding evidence (and searches all 3 sources).
        await ask_again(app, pilot)
        assert "whole library" in status(app, "#ask-scope")
        assert len({p.source_id for p in app.screen.found.passages}) == 3

    asyncio.run(drive(app, steps))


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
        reader = app.screen
        assert isinstance(reader, AnswerReader)
        meta = status(app, "#answer-meta")
        assert "Not enough evidence to answer" in meta and "Answered" not in meta
        body_text = reader_text(reader)
        assert "Summary" not in body_text and "when BM25 was introduced" in body_text
        assert reader.query_one("#answer-open", Button).disabled
        # On-demand Evidence details still lists what was sent.
        await pilot.press("i")
        await settle(app, pilot)
        assert isinstance(app.screen, EvidenceDetailsScreen)
        assert app.screen.query_one("#details-list", OptionList).option_count > 0

    asyncio.run(drive(app, steps))
