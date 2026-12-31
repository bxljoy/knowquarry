"""Ask your library (XIA-102): question → evidence → one reviewed send → answer.

Evidence is found locally and works without an engine. Nothing is sent until the user
confirms the review, which shows exactly what will be sent; the reviewed bytes are the
ones dispatched, once. Answers are saved locally and reopened without any model call.
"""

import asyncio
import threading
from dataclasses import dataclass
from time import monotonic
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalGroup, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Collapsible,
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    Static,
)
from textual.widgets.option_list import Option

from . import answers, engines, services
from .analysis_ui import AnalysisChoice
from .answers import Freshness, Status, Support
from .archive import Failure
from .batch_ui import PROBLEMS
from .batch_ui import Ask as Choose
from .evidence import NoteRef
from .evidence_ui import FindEvidenceScreen, origin
from .note_render import clean
from .notes_ui import NoteReader
from .runtime import ErrorCode, RunDiagnostics
from .transcript_ui import TranscriptReader

STATUS = {
    Status.ANSWERED: "Answered from the evidence",
    Status.PARTIAL: "Partly answered: evidence covers part of the question",
    Status.INSUFFICIENT: "Not enough evidence to answer",
}
NONE_VERIFIED = "No verified answer: see Unverified below"
NO_STATEMENTS = "No answer: it has no statements"
SUPPORT = {
    Support.SOURCES: "From passages",
    Support.INFERENCE: "Inference — not stated by the sources",
    Support.CONFLICT: "Disagreement in passages",
}
FRESH = {
    Freshness.CURRENT: "",
    Freshness.CHANGED: "changed since this answer",
    Freshness.MISSING: "no longer in your library",
    Freshness.UNREADABLE: "can't be read now",
}
EXCERPT = 180


@dataclass(frozen=True)
class _Sending:
    """State of one in-flight Ask request."""

    cancel: threading.Event
    started: float
    provider: str
    model: str | None
    effort: str | None


class AskScreen(FindEvidenceScreen):
    """Find evidence for a question, then optionally answer it with the chosen engine."""

    INTRO = (
        "Ask a question and press Enter. Searches your whole library on this computer; "
        "nothing is sent until you review and generate."
    )
    BINDINGS: ClassVar = [
        *FindEvidenceScreen.BINDINGS,
        Binding("g", "answer", "Answer with AI"),
        Binding("v", "saved", "Saved answers"),
    ]
    DEFAULT_CSS = """
    AskScreen #ask-scope { height: auto; padding: 0 1; color: $text-muted; }
    """

    def __init__(self, workspace, config, question="", *, from_filtered=False):
        super().__init__(workspace, question)
        self.config = config
        self.from_filtered = from_filtered
        self.asked = None  # The question the listed evidence was found for.
        self.sending = None  # _Sending while a question is out.

    def compose(self) -> ComposeResult:
        yield Header()
        yield Input(
            self.question,
            placeholder="Ask a question, or type key words (Enter)",
            id="evidence-question",
        )
        yield Input(
            placeholder="Key words: found from the question; edit and press Enter",
            compact=True,
            id="evidence-terms",
        )
        if self.from_filtered:
            yield Static(
                "Scope: whole library (current Library filters are not applied).",
                id="ask-scope",
                markup=False,
            )
        yield Static(self.INTRO, id="evidence-status", markup=False)
        yield OptionList(id="evidence-passages", markup=False)
        with Horizontal(id="evidence-actions"):
            yield from self.actions()
        yield Footer()

    def actions(self):
        yield Button("Back", id="evidence-back")
        yield Button("Open", id="evidence-open", disabled=True)
        yield Button("Include", id="evidence-toggle", disabled=True)
        yield Button(
            "Answer with AI…", id="ask-answer", variant="warning", disabled=True
        )
        yield Button("Saved", id="ask-saved")
        yield Button("Cancel", id="ask-cancel", variant="error")

    def on_mount(self):
        super().on_mount()
        self.query_one("#ask-cancel").display = False
        self.clock = self.set_interval(1, self.show_sending, pause=True)

    def on_unmount(self):
        if self.sending is not None:
            self.sending.cancel.set()
        super().on_unmount()

    @on(Input.Submitted, "#evidence-question")
    def ask(self):
        if self.sending is not None:
            return
        super().ask()

    @on(Input.Submitted, "#evidence-terms")
    def ask_terms(self):
        if self.sending is not None:
            return
        super().ask_terms()

    def run(self, terms):
        if self.sending is not None:
            return
        self.asked = answers.plain(self.query_one("#evidence-question", Input).value)
        super().run(terms)

    def update_buttons(self):
        if self.sending is not None:
            for name in ("open", "toggle"):
                self.query_one(f"#evidence-{name}", Button).disabled = True
            self.query_one("#ask-answer", Button).disabled = True
            return
        super().update_buttons()
        self.query_one("#ask-answer", Button).disabled = not self.included

    def render_passages(self, highlighted=0):
        super().render_passages(highlighted)
        self.query_one("#ask-answer", Button).disabled = (
            self.sending is not None or not self.included
        )

    @on(Button.Pressed, "#evidence-toggle")
    def action_toggle(self):
        if self.sending is not None:
            return
        super().action_toggle()

    def action_question(self):
        if self.sending is not None:
            return
        super().action_question()

    @on(OptionList.OptionSelected)
    @on(Button.Pressed, "#evidence-open")
    def open_passage(self):
        if self.sending is not None:
            return
        super().open_passage()

    @on(Button.Pressed, "#ask-answer")
    def action_answer(self):
        if self.sending is not None or not self.included:
            return
        if self.app.batch_running:
            self.status(
                "A batch analysis is running. Wait for it to finish before "
                "generating an answer. Nothing was sent."
            )
            return
        question = answers.plain(self.query_one("#evidence-question", Input).value)
        if question != self.asked:
            self.status(
                "The question changed. Press Enter to find evidence for it first."
            )
            return
        if self.config.runtime is None:
            self.app.push_screen(
                Choose(
                    "AI answers are not set up",
                    "Choose an AI engine in Settings first. Nothing was sent. Finding "
                    "evidence works without one.",
                    [("settings", "Open Settings")],
                    "Not now",
                ),
                lambda choice: self.dismiss(choice) if choice else None,
            )
            return
        self.pack(question, self.included)

    @work(exclusive=True, group="ask-pack")
    async def pack(self, question, passages):
        try:
            root = services.workspace_root(self.workspace)
            packet = await asyncio.to_thread(answers.pack, root, question, passages)
        except Failure as exc:
            self.status(str(exc))
            return
        except PROBLEMS:
            self.status("Could not read this workspace. Nothing was sent.")
            return
        if self.app.batch_running:
            self.status(
                "A batch analysis is running. Wait for it to finish before "
                "generating an answer. Nothing was sent."
            )
            return
        self.app.push_screen(
            ConfirmAsk(packet, self.config),
            lambda reviewed: self.after_review(reviewed, question, passages),
        )

    def after_review(self, reviewed, question, passages):
        if reviewed is None:
            self.status("Not sent. Nothing left this computer.")
            return
        if self.app.batch_running:
            self.status(
                "A batch analysis started while you were reviewing. Wait for it "
                "to finish before generating an answer. Nothing was sent."
            )
            return
        # Only what was reviewed: a changed question or selection needs a new review.
        current = answers.plain(self.query_one("#evidence-question", Input).value)
        if (
            current != reviewed.packet.question
            or question != reviewed.packet.question
            or self.included != passages
            or [p.text for p in passages] != [i.text for i in reviewed.packet.items]
        ):
            self.status(
                "The question or evidence changed. Nothing was sent; review it again."
            )
            return
        cancel = threading.Event()
        settings = reviewed.settings
        self.sending = _Sending(
            cancel=cancel,
            started=monotonic(),
            provider=settings.provider,
            model=settings.model,
            effort=settings.reasoning_effort,
        )
        self.busy(True)
        self.show_sending()
        self.clock.resume()
        record = RunDiagnostics(cancel=cancel)
        self.dispatch(reviewed, record)

    def busy(self, sending):
        for selector in ("#evidence-question", "#evidence-terms", "#evidence-passages"):
            self.query_one(selector).disabled = sending
        for name in (
            "#evidence-back",
            "#evidence-open",
            "#evidence-toggle",
            "#ask-saved",
        ):
            self.query_one(name, Button).disabled = sending
        self.query_one("#ask-cancel").display = sending
        self.query_one("#ask-answer", Button).disabled = sending or not self.included
        if sending:
            self.query_one("#ask-cancel").focus()
        else:
            self.update_buttons()

    def show_sending(self):
        if self.sending is not None:
            engine = engines.maker(self.sending.provider)
            model = self.sending.model or "provider default"
            effort = engines.effort_label(self.sending.effort)
            elapsed = int(monotonic() - self.sending.started)
            self.status(
                f"Asking {engine} ({model}, {effort})… {elapsed} s. Cancel or Esc stops it."
            )

    @work(thread=True, exclusive=True, group="ask-send")
    def dispatch(self, reviewed, record):
        outcome = None
        try:
            root = services.workspace_root(self.workspace)
            outcome = answers.send(root, reviewed, record)
            message = outcome.problem
        except answers.InvalidAnswer as exc:
            message = (
                f"The engine's answer did not follow the expected format ({exc}) "
                "It was not kept."
            )
        except Failure as exc:
            code = getattr(exc, "code", None)
            if code == ErrorCode.CANCELLED:
                message = "Canceled. No answer was kept."
            elif code == ErrorCode.BUSY:
                message = (
                    "Another analysis or batch is already running. "
                    "Wait for it to finish. No answer was kept."
                )
            else:
                message = f"{exc} No answer was kept."
        except PROBLEMS:
            message = "Could not complete the request. No answer was kept."
        if outcome is not None and not message:
            message = "Answer saved. Press v to see saved answers."
        if record.notice and record.notice not in message:
            message = f"{message} {record.notice}"
        self.app.call_from_thread(self.sent, outcome, message)

    def sent(self, outcome, message):
        self.clock.pause()
        self.sending = None
        self.busy(False)
        self.status(message)
        if outcome is not None:
            problems = (outcome.problem, outcome.notice)
            self.open_answer(outcome.saved, " ".join(filter(None, problems)))

    @on(Button.Pressed, "#ask-cancel")
    def stop(self):
        if self.sending is not None:
            self.sending.cancel.set()
            self.status("Stopping…")

    def action_back(self):
        if self.sending is not None:
            self.stop()
        else:
            self.dismiss()

    @on(Button.Pressed, "#ask-saved")
    def action_saved(self):
        if self.sending is None:
            self.app.push_screen(SavedAnswers(self.workspace))

    def open_answer(self, saved, problem=""):
        # Just sent: every passage is as it was packed.
        fresh = {item.id: Freshness.CURRENT for item in saved.packet.items}
        self.app.push_screen(AnswerReader(self.workspace, saved, fresh, problem))


def _format_sources(packet):
    lines = []
    for title, from_note, count in answers.selected_sources(packet):
        kind = "Learning note" if from_note else "Transcript, no note"
        noun = "passage" if count == 1 else "passages"
        lines.append(f"• {title} — {kind} ({count} {noun})")
    return "\n".join(lines)


class ConfirmAsk(ModalScreen[answers.Reviewed | None]):
    """The one confirmation: what will be sent, to whom, and how big it is."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ConfirmAsk { align: center middle; }
    ConfirmAsk > Vertical { width: 96%; max-width: 84; height: 92%; border: round $warning; padding: 0 1; background: $surface; }
    ConfirmAsk VerticalScroll { height: 1fr; }
    ConfirmAsk #ask-title { text-style: bold; height: 1; }
    ConfirmAsk #ask-problem { color: $error; height: auto; }
    ConfirmAsk #ask-details { height: auto; }
    ConfirmAsk #ask-disclosure { color: $text-muted; height: auto; margin-top: 1; }
    ConfirmAsk Collapsible { padding: 0; margin: 0; }
    ConfirmAsk .buttons { margin: 0; }
    ConfirmAsk .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, packet, config):
        super().__init__()
        self.packet = packet
        self.config = config
        self.reviewed = None

    def compose(self) -> ComposeResult:
        source_count = len(answers.selected_sources(self.packet))
        with Vertical():
            yield Label("Generate an answer?", id="ask-title")
            with VerticalScroll(id="ask-scroll", can_focus=True):
                yield AnalysisChoice(self.config)
                yield Static("", id="ask-problem", markup=False)
                yield Static("", id="ask-details", markup=False)
                with Collapsible(
                    title=f"Selected sources ({source_count})",
                    collapsed=False,
                    id="ask-sources",
                ):
                    yield Static(
                        _format_sources(self.packet),
                        id="ask-sources-list",
                        markup=False,
                    )
                yield Static(answers.DISCLOSURE, id="ask-disclosure", markup=False)
                with Collapsible(title="Exactly what is sent", id="ask-exact"):
                    yield Static("", id="ask-sent", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="ask-cancel-review")
                yield Button(
                    "Generate answer",
                    id="ask-send",
                    variant="warning",
                    disabled=True,
                )

    def on_mount(self):
        self.query_one("#ask-problem").display = False
        self.query_one("#ask-cancel-review", Button).focus()

    @property
    def choice(self):
        return self.query_one(AnalysisChoice)

    def _set_problem(self, text):
        widget = self.query_one("#ask-problem", Static)
        widget.update(f"! {text}" if text else "")
        widget.display = bool(text)

    @on(AnalysisChoice.Changed)
    def check(self):
        # What was shown no longer applies, so it can't be confirmed either.
        self.reviewed = None
        self.query_one("#ask-send", Button).disabled = True
        self.query_one("#ask-details", Static).update("")
        self.query_one("#ask-sent", Static).update("")
        self._set_problem(self.choice.problem())
        settings = self.choice.settings()
        if settings is None:
            return
        try:
            reviewed = answers.review(self.packet, settings)
        except Failure as exc:
            self._set_problem(str(exc))
            return
        self.show(reviewed)

    def show(self, reviewed):
        self.reviewed = reviewed
        settings = reviewed.settings
        engine = engines.ENGINES[settings.provider]
        items = reviewed.packet.items
        kinds = f"{len(items) - reviewed.from_transcripts} from learning notes"
        if reviewed.from_transcripts:
            kinds += f", {reviewed.from_transcripts} from transcripts without a note"
        self.query_one("#ask-details", Static).update(
            f"Question: {reviewed.packet.question}\n"
            f"Evidence: {len(items)} passages from {reviewed.sources} sources ({kinds})\n"
            f"Request size: {reviewed.size:,} bytes · KnowQuarry sends once, never retries\n"
            f"Provider: {engine.route} · Sign-in: {engine.sign_in}\n"
            f"{engine.terms}\n\n"
            "Sending sends only this question and the selected passages to the provider, "
            "and saves the answer locally in this workspace."
        )
        self.query_one("#ask-sent", Static).update(
            "Instructions:\n"
            + reviewed.prompt
            + "\n\nEvidence (stdin):\n"
            + reviewed.payload.decode()
        )
        self.query_one("#ask-send", Button).disabled = not self.choice.ready

    @on(Button.Pressed, "#ask-cancel-review")
    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#ask-send")
    def confirm(self):
        # Only exactly what is shown, even if the choice has just changed.
        if (
            self.reviewed is None
            or self.query_one("#ask-send", Button).disabled
            or self.reviewed.settings != self.choice.settings()
        ):
            return
        self.dismiss(self.reviewed)


def _headline(answer):
    """The engine's own status, unless there is nothing verified to go with it."""
    if answer.status is Status.INSUFFICIENT or answer.any_verified:
        return STATUS[answer.status]
    return NONE_VERIFIED if answer.unverified else NO_STATEMENTS


def _chip_label(cite_id, state):
    if state is Freshness.CHANGED:
        return f"[{cite_id} · changed]"
    if state is Freshness.MISSING:
        return f"[{cite_id} · missing]"
    if state is Freshness.UNREADABLE:
        return f"[{cite_id} · unreadable]"
    return f"[{cite_id}]"


def _cite_summary(item, state):
    return f"{_chip_label(item.id, state)} {clean(item.title)} · {origin(item)}"


def _chip_rows(chips, limit=50):
    rows, current, width = [], [], 0
    for chip in chips:
        size = len(chip.label_text) + 2
        if current and width + size > limit:
            rows.append(current)
            current, width = [], 0
        current.append(chip)
        width += size
    if current:
        rows.append(current)
    return rows


class CiteChip(Static):
    """One compact focusable citation chip (e.g. [E3]) inside the answer reader."""

    can_focus = True
    BINDINGS: ClassVar = [Binding("enter", "activate", "Open citation", show=False)]
    DEFAULT_CSS = """
    CiteChip {
        width: auto;
        height: 1;
        padding: 0 1;
        color: $accent;
        text-style: bold;
    }
    CiteChip.stale { color: $warning; }
    CiteChip.missing { color: $error; }
    CiteChip:focus {
        background: $accent;
        color: $text;
        text-style: bold reverse;
    }
    """

    class Focused(Message):
        def __init__(self, chip):
            super().__init__()
            self.chip = chip

    class Activated(Message):
        def __init__(self, chip):
            super().__init__()
            self.chip = chip

    def __init__(self, cite_id, state):
        classes = (
            "stale"
            if state is Freshness.CHANGED
            else "missing"
            if state in (Freshness.MISSING, Freshness.UNREADABLE)
            else ""
        )
        label = _chip_label(cite_id, state)
        super().__init__(label, classes=classes, markup=False)
        self.cite_id = cite_id
        self.state = state
        self.label_text = label

    def on_focus(self):
        self.post_message(self.Focused(self))

    def on_click(self):
        self.focus()
        self.post_message(self.Activated(self))

    def action_activate(self):
        self.post_message(self.Activated(self))


def _open_item(screen, workspace, item, state, on_return=None):
    """Open one cited passage (note statement or transcript paragraph) without AI."""
    if state is Freshness.MISSING:
        screen.status(
            f"{item.id} is no longer in your library. Nothing else was opened."
        )
        return False
    if state is Freshness.UNREADABLE:
        screen.status(
            f"{item.id} can't be read now. Check access to the workspace folder."
        )
        return False
    try:
        root = services.workspace_root(workspace)
    except Failure as exc:
        screen.status(str(exc))
        return False
    if isinstance(item.ref, NoteRef):
        path = answers.note_file(root, item.ref)
        ordinal = answers.note_ordinal(root, item.ref)
        reader = NoteReader(workspace, path, item.ref.section, ordinal)
    else:
        reader = TranscriptReader(workspace, item.source_id, item.ref.first)
    if state is Freshness.CHANGED:
        screen.status(
            f"{item.id} changed since this answer. Opening what it cited then."
        )
    else:
        screen.status("")
    screen.app.push_screen(reader, on_return)
    return True


def _evidence_option(item, state):
    text = Text()
    text.append(f"[{item.id}] ", "bold")
    text.append(clean(item.title), "bold")
    text.append(f"\n    {origin(item)}", "dim" if item.from_note else "italic yellow")
    if marker := FRESH[state]:
        text.append(f" · {marker}", "bold red")
    # An answer saved by an earlier version keeps the text as it was sent.
    body = " ".join(clean(item.text).split())
    if len(body) > EXCERPT:
        body = body[: EXCERPT - 1] + "…"
    text.append(f"\n    {body}")
    return Option(text, id=f"detail-{item.id}")


class EvidenceDetailsScreen(ModalScreen[None]):
    """On-demand evidence details: full disclosure, source titles, metadata and excerpts."""

    BINDINGS: ClassVar = [Binding("escape", "close", "Close")]
    DEFAULT_CSS = """
    EvidenceDetailsScreen { align: center middle; }
    EvidenceDetailsScreen > Vertical { width: 96%; max-width: 96; height: 92%; border: round $primary; padding: 0 1; background: $surface; }
    EvidenceDetailsScreen #details-title { text-style: bold; height: 1; }
    EvidenceDetailsScreen #details-disclosure { color: $text-muted; height: auto; margin-bottom: 1; }
    EvidenceDetailsScreen #details-list { height: 1fr; border: none; }
    EvidenceDetailsScreen #details-status { height: auto; color: $warning; }
    EvidenceDetailsScreen .buttons { margin: 0; }
    EvidenceDetailsScreen .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, workspace, packet, freshness, initial=None):
        super().__init__()
        self.workspace = workspace
        self.packet = packet
        self.freshness = freshness
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(
                f"Evidence sent ({len(self.packet.items)} passages)",
                id="details-title",
            )
            yield Static(answers.DISCLOSURE, id="details-disclosure", markup=False)
            yield OptionList(id="details-list", markup=False)
            yield Static("", id="details-status", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Close", id="details-close")
                yield Button("Open source", id="details-open", variant="primary")

    def on_mount(self):
        self.query_one("#details-status").display = False
        listing = self.query_one("#details-list", OptionList)
        listing.add_options(
            _evidence_option(item, self.freshness.get(item.id, Freshness.CURRENT))
            for item in self.packet.items
        )
        if self.packet.items:
            ids = [item.id for item in self.packet.items]
            listing.highlighted = ids.index(self.initial) if self.initial in ids else 0
            listing.focus()
        else:
            self.query_one("#details-open", Button).disabled = True

    def status(self, text):
        widget = self.query_one("#details-status", Static)
        widget.update(text)
        widget.display = bool(text)

    def selected_item(self):
        listing = self.query_one("#details-list", OptionList)
        if listing.highlighted is None or not self.packet.items:
            return None
        return self.packet.items[listing.highlighted]

    @on(OptionList.OptionSelected, "#details-list")
    @on(Button.Pressed, "#details-open")
    def open_selected(self):
        item = self.selected_item()
        if item is None:
            return
        state = self.freshness.get(item.id, Freshness.CURRENT)
        _open_item(self, self.workspace, item, state)

    @on(Button.Pressed, "#details-close")
    def action_close(self):
        self.dismiss(None)


class AnswerReader(Screen):
    """Readable answer first; compact focusable citations; full evidence on demand."""

    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("left", "previous_cite", "Prev citation", show=False),
        Binding("right", "next_cite", "Next citation", show=False),
        Binding("up", "scroll_up", "Scroll up", show=False),
        Binding("down", "scroll_down", "Scroll down", show=False),
        Binding("pageup", "page_up", "Page up", show=False),
        Binding("pagedown", "page_down", "Page down", show=False),
        Binding("home", "scroll_top", "Top", show=False),
        Binding("end", "scroll_bottom", "Bottom", show=False),
        Binding("i", "evidence", "Evidence"),
        Binding("d", "delete", "Delete"),
    ]
    DEFAULT_CSS = """
    AnswerReader #answer-body { height: 1fr; padding: 0 1; }
    AnswerReader #answer-body:focus { border-left: tall $accent; }
    AnswerReader #answer-question { text-style: bold; color: $text; width: 1fr; height: auto; }
    AnswerReader #answer-meta { color: $text-muted; width: 1fr; height: auto; }
    AnswerReader #answer-notices { color: $warning; text-style: bold; width: 1fr; height: auto; margin-top: 1; }
    AnswerReader #answer-disclosure { color: $text-muted; width: 1fr; height: auto; margin-top: 1; }
    AnswerReader .section-heading { text-style: bold underline; color: $text; width: 1fr; height: auto; margin-top: 1; }
    AnswerReader .section-unverified { text-style: bold underline; color: $error; width: 1fr; height: auto; margin-top: 1; }
    AnswerReader .claim-text { color: $text; width: 1fr; height: auto; margin-top: 1; }
    AnswerReader .side-text { color: $text; width: 1fr; height: auto; padding-left: 2; }
    AnswerReader .claim-meta { color: $text-muted; width: 1fr; height: auto; padding-left: 2; }
    AnswerReader .claim-inference { color: $accent; text-style: italic; width: 1fr; height: auto; padding-left: 2; }
    AnswerReader .claim-problem { color: $error; text-style: bold; width: 1fr; height: auto; padding-left: 2; }
    AnswerReader .cite-row { width: 1fr; height: auto; padding-left: 2; }
    AnswerReader #answer-cite-info { height: auto; max-height: 2; padding: 0 1; color: $text-muted; }
    AnswerReader #answer-status { height: auto; max-height: 2; padding: 0 1; color: $warning; }
    AnswerReader .buttons { margin: 0; padding: 0 1; }
    AnswerReader .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, workspace, saved, freshness, problem=""):
        super().__init__()
        self.workspace = workspace
        self.saved = saved
        self.freshness = freshness
        self.problem = problem
        self.chips = []
        self.active_chip = None

    def _notices(self):
        answer = self.saved.answer
        lines = []
        cited = set(answer.cited)
        stale_cited = [
            i
            for i, f in self.freshness.items()
            if f is not Freshness.CURRENT and i in cited
        ]
        if stale_cited:
            noun = "passage" if len(stale_cited) == 1 else "passages"
            lines.append(
                f"! {len(stale_cited)} cited {noun} changed or removed since this answer."
            )
        if answer.unverified:
            count = len(answer.unverified)
            noun = "statement" if count == 1 else "statements"
            lines.append(
                f"! {count} {noun} listed under Unverified (problems with citations)."
            )
        lines.extend(f"! {notice}" for notice in answer.notices)
        return lines

    def _meta_line(self):
        saved, answer = self.saved, self.saved.answer
        return " · ".join(
            (
                _headline(answer),
                engines.maker(saved.engine),
                saved.model or "provider default",
                engines.effort_label(saved.effort),
                saved.created[:16].replace("T", " "),
            )
        )

    def _claim_widgets(self, claim, prefix="• ", text_class="claim-text"):
        yield Static(f"{prefix}{claim.text}", classes=text_class, markup=False)
        if claim.problem:
            yield Static(
                f"{SUPPORT[claim.support]} · Unverified: {claim.problem}",
                classes="claim-problem",
                markup=False,
            )
        elif claim.support is Support.INFERENCE:
            yield Static(
                SUPPORT[claim.support], classes="claim-inference", markup=False
            )
        else:
            yield Static(SUPPORT[claim.support], classes="claim-meta", markup=False)
        valid_cites = [
            cite for cite in claim.cites if self.saved.packet.item(cite) is not None
        ]
        marked = [
            f"{cite} ({mark})"
            for cite in valid_cites
            if (mark := self.saved.packet.item(cite).mark)
        ]
        if marked:
            yield Static(
                f"Doesn't count as a source: {', '.join(marked)}",
                classes="claim-meta",
                markup=False,
            )
        if valid_cites:
            chips = [
                CiteChip(cite, self.freshness.get(cite, Freshness.CURRENT))
                for cite in valid_cites
            ]
            self.chips.extend(chips)
            for row in _chip_rows(chips):
                yield HorizontalGroup(*row, classes="cite-row")

    def compose(self) -> ComposeResult:
        saved, answer = self.saved, self.saved.answer
        notices = self._notices()
        yield Header()
        with VerticalScroll(id="answer-body", can_focus=True):
            yield Static(
                f"Question: {saved.packet.question}",
                id="answer-question",
                markup=False,
            )
            yield Static(self._meta_line(), id="answer-meta", markup=False)
            if notices:
                yield Static("\n".join(notices), id="answer-notices", markup=False)
            yield Static(answers.SHORT_DISCLOSURE, id="answer-disclosure", markup=False)
            verified_summary = [c for c in answer.summary if c.verified]
            if verified_summary:
                yield Static("Summary", classes="section-heading", markup=False)
                for claim in verified_summary:
                    yield from self._claim_widgets(claim)
            verified_points = [c for c in answer.points if c.verified]
            if verified_points:
                yield Static("Points", classes="section-heading", markup=False)
                for claim in verified_points:
                    yield from self._claim_widgets(claim)
            verified_conflicts = [c for c in answer.conflicts if c.verified]
            if verified_conflicts:
                yield Static("Disagreements", classes="section-heading", markup=False)
                for conflict in verified_conflicts:
                    yield Static(
                        f"• {conflict.text}" if conflict.text else "•",
                        classes="claim-text",
                        markup=False,
                    )
                    for side in conflict.sides:
                        yield from self._claim_widgets(
                            side, prefix="– ", text_class="side-text"
                        )
            if answer.gaps:
                yield Static(
                    "Not covered by the evidence",
                    classes="section-heading",
                    markup=False,
                )
                for gap in answer.gaps:
                    yield Static(f"• {gap}", classes="claim-text", markup=False)
            if answer.unverified:
                yield Static(
                    "Unverified: problems with citations",
                    classes="section-unverified",
                    markup=False,
                )
                for found in answer.unverified:
                    if isinstance(found, answers.Conflict):
                        yield Static(
                            f"• Disagreement: {found.text}",
                            classes="claim-text",
                            markup=False,
                        )
                        yield Static(
                            f"Unverified: {found.problem}",
                            classes="claim-problem",
                            markup=False,
                        )
                        for side in found.sides:
                            yield from self._claim_widgets(
                                side, prefix="– ", text_class="side-text"
                            )
                    else:
                        yield from self._claim_widgets(found)
            if not (
                verified_summary
                or verified_points
                or verified_conflicts
                or answer.gaps
                or answer.unverified
            ):
                yield Static(
                    "The answer has no statements.",
                    classes="claim-meta",
                    markup=False,
                )
        yield Static("", id="answer-cite-info", markup=False)
        yield Static(self.problem, id="answer-status", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Back", id="answer-back")
            yield Button(
                "Open",
                id="answer-open",
                variant="primary",
                disabled=not self.chips,
            )
            yield Button("Evidence", id="answer-evidence")
            yield Button("Delete", id="answer-delete", disabled=self.saved.id is None)
        yield Footer()

    def on_mount(self):
        self.query_one("#answer-status").display = bool(self.problem)
        if self.chips:
            self._select_chip(self.chips[0])
        else:
            self.query_one("#answer-cite-info").display = False
        # Start at the top of the answer so question, notices and disclosure are visible.
        self.query_one("#answer-body").focus()

    def _select_chip(self, chip):
        self.active_chip = chip
        item = self.saved.packet.item(chip.cite_id)
        info = self.query_one("#answer-cite-info", Static)
        if item is not None:
            info.update(_cite_summary(item, chip.state))
            info.display = True
        else:
            info.update("")
            info.display = False

    @on(CiteChip.Focused)
    def chip_focused(self, event):
        self._select_chip(event.chip)

    @on(CiteChip.Activated)
    def chip_activated(self, event):
        self._select_chip(event.chip)
        self.open_cite()

    def status(self, text):
        widget = self.query_one("#answer-status", Static)
        widget.update(text)
        widget.display = bool(text)

    def _move_cite(self, step):
        if not self.chips:
            return
        if self.focused in self.chips:
            index = (self.chips.index(self.focused) + step) % len(self.chips)
        else:
            index = 0 if step > 0 else len(self.chips) - 1
        chip = self.chips[index]
        chip.focus()
        chip.scroll_visible(animate=False)

    def action_next_cite(self):
        self._move_cite(1)

    def action_previous_cite(self):
        self._move_cite(-1)

    def action_scroll_up(self):
        self.query_one("#answer-body", VerticalScroll).scroll_up(animate=False)

    def action_scroll_down(self):
        self.query_one("#answer-body", VerticalScroll).scroll_down(animate=False)

    def action_page_up(self):
        self.query_one("#answer-body", VerticalScroll).scroll_page_up(animate=False)

    def action_page_down(self):
        self.query_one("#answer-body", VerticalScroll).scroll_page_down(animate=False)

    def action_scroll_top(self):
        self.query_one("#answer-body", VerticalScroll).scroll_home(animate=False)

    def action_scroll_bottom(self):
        self.query_one("#answer-body", VerticalScroll).scroll_end(animate=False)

    def _restore_position(self, saved_focus, saved_y):
        body = self.query_one("#answer-body", VerticalScroll)
        if saved_focus is not None and saved_focus.is_mounted:
            saved_focus.focus()
        body.scroll_to(y=saved_y, animate=False)

    @on(Button.Pressed, "#answer-open")
    def open_cite(self):
        chip = self.active_chip
        if chip is None:
            return
        item = self.saved.packet.item(chip.cite_id)
        if item is None:
            return
        saved_focus = self.focused
        saved_y = self.query_one("#answer-body", VerticalScroll).scroll_target_y
        _open_item(
            self,
            self.workspace,
            item,
            chip.state,
            on_return=lambda _=None: self._restore_position(saved_focus, saved_y),
        )

    @on(Button.Pressed, "#answer-evidence")
    def action_evidence(self):
        saved_focus = self.focused
        saved_y = self.query_one("#answer-body", VerticalScroll).scroll_target_y
        initial = self.active_chip.cite_id if self.active_chip else None
        self.app.push_screen(
            EvidenceDetailsScreen(
                self.workspace, self.saved.packet, self.freshness, initial=initial
            ),
            lambda _=None: self._restore_position(saved_focus, saved_y),
        )

    @on(Button.Pressed, "#answer-back")
    def action_back(self):
        self.dismiss(None)

    @on(Button.Pressed, "#answer-delete")
    def action_delete(self):
        if self.saved.id is None:
            return
        self.app.push_screen(
            Choose(
                "Delete this saved answer?",
                "Only the answer is deleted. The notes and transcripts it cites are kept.",
                [("delete", "Delete answer")],
                "Keep",
            ),
            self.after_delete,
        )

    def after_delete(self, choice):
        if choice != "delete":
            return
        try:
            answers.delete(services.workspace_root(self.workspace), self.saved.id)
        except (Failure, OSError) as exc:
            self.status(f"Could not delete it: {exc}")
            return
        self.dismiss("deleted")


class SavedAnswers(Screen):
    """Answers saved in this workspace, newest first. Opening one sends nothing."""

    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("d", "delete", "Delete"),
    ]
    DEFAULT_CSS = """
    SavedAnswers #saved-list { height: 1fr; border: none; }
    SavedAnswers #saved-status { height: auto; padding: 0 1; }
    SavedAnswers .buttons { margin: 0; padding: 0 1; }
    SavedAnswers .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.listed = ()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Label("Saved answers", classes="title")
        yield OptionList(id="saved-list", markup=False)
        yield Static("Reading saved answers…", id="saved-status", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Back", id="saved-back")
            yield Button("Open", id="saved-open", variant="primary", disabled=True)
            yield Button("Delete", id="saved-delete", disabled=True)
        yield Footer()

    def on_mount(self):
        self.load()

    def status(self, text):
        self.query_one("#saved-status", Static).update(text)

    def _update_buttons(self):
        empty = not self.listed
        self.query_one("#saved-open", Button).disabled = empty
        self.query_one("#saved-delete", Button).disabled = empty

    @work(exclusive=True, group="saved")
    async def load(self, highlighted=0):
        try:
            root = services.workspace_root(self.workspace)
            self.listed, damaged = await asyncio.to_thread(answers.recent, root)
        except (Failure, OSError, RuntimeError) as exc:
            self.listed, damaged = (), 0
            self.status(f"Could not read saved answers: {exc}")
        else:
            text = (
                f"{len(self.listed)} saved answer{'s' * (len(self.listed) != 1)}. "
                "Opening one sends nothing."
                if self.listed
                else ""
                if damaged
                else "No saved answers yet. Ask a question with a for one."
            )
            if damaged:
                text += f" {damaged} could not be read and are not listed."
            self.status(text.strip())
        listing = self.query_one("#saved-list", OptionList)
        listing.clear_options()
        listing.add_options(
            Option(Text(f"{x.created[:16].replace('T', ' ')}  {x.question}"), x.id)
            for x in self.listed
        )
        if self.listed:
            listing.highlighted = min(highlighted, len(self.listed) - 1)
            listing.focus()
        self._update_buttons()

    def selected(self):
        listing = self.query_one("#saved-list", OptionList)
        if listing.highlighted is None or not self.listed:
            return None, None
        return listing.highlighted, self.listed[listing.highlighted]

    @on(OptionList.OptionSelected, "#saved-list")
    @on(Button.Pressed, "#saved-open")
    def open_selected(self):
        _, listing = self.selected()
        if listing is not None:
            self.reopen(listing.id)

    @work(exclusive=True, group="saved-open")
    async def reopen(self, answer_id):
        def load():
            root = services.workspace_root(self.workspace)
            saved = answers.read(root, answer_id)
            return saved, answers.freshness(root, saved.packet)

        try:
            saved, freshness = await asyncio.to_thread(load)
        except Failure as exc:
            self.status(str(exc))
            return
        except (OSError, ValueError):
            self.status("This saved answer could not be read.")
            return
        self.app.push_screen(
            AnswerReader(self.workspace, saved, freshness),
            lambda result: self.load(self.selected()[0] or 0) if result else None,
        )

    @on(Button.Pressed, "#saved-delete")
    def action_delete(self):
        index, listing = self.selected()
        if listing is None:
            return
        self.app.push_screen(
            Choose(
                "Delete this saved answer?",
                f"{listing.question}\n\nOnly the answer is deleted. The notes and "
                "transcripts it cites are kept.",
                [("delete", "Delete answer")],
                "Keep",
            ),
            lambda choice: self.after_delete(choice, index, listing.id),
        )

    def after_delete(self, choice, index, answer_id):
        if choice != "delete":
            return
        try:
            answers.delete(services.workspace_root(self.workspace), answer_id)
        except (Failure, OSError) as exc:
            self.status(f"Could not delete it: {exc}")
            return
        self.load(index)

    @on(Button.Pressed, "#saved-back")
    def action_back(self):
        self.dismiss()
