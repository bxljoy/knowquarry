"""Ask your library (XIA-102): question → evidence → one reviewed send → answer.

Evidence is found locally and works without an engine. Nothing is sent until the user
confirms the review, which shows exactly what will be sent; the reviewed bytes are the
ones dispatched, once. Answers are saved locally and reopened without any model call.
"""

import asyncio
import threading
from time import monotonic
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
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

from . import answers, engines
from .analysis_ui import AnalysisChoice
from .answers import Freshness, Status, Support
from .archive import Failure
from .batch_ui import PROBLEMS
from .batch_ui import Ask as Choose
from .evidence import NoteRef
from .evidence_ui import FindEvidenceScreen, origin
from .notes_ui import NoteReader
from .runtime import ErrorCode, RunDiagnostics, RuntimeFailure
from .transcript_ui import TranscriptReader

STATUS = {
    Status.ANSWERED: "Answered from the evidence",
    Status.PARTIAL: "Partly answered: the evidence covers only part of the question",
    Status.INSUFFICIENT: "Not enough evidence to answer",
}
SUPPORT = {
    Support.SOURCES: "Stated in the passages",
    Support.INFERENCE: "Inference, not stated in the passages",
    Support.CONFLICT: "The passages disagree",
}
FRESH = {
    Freshness.CURRENT: "",
    Freshness.CHANGED: "changed since this answer",
    Freshness.MISSING: "no longer in your library",
}


class AskScreen(FindEvidenceScreen):
    """Find evidence for a question, then optionally answer it with the chosen engine."""

    INTRO = (
        "Ask a question and press Enter. Passages are found on this computer; nothing is "
        "sent until you review it and choose Send."
    )
    BINDINGS: ClassVar = [
        *FindEvidenceScreen.BINDINGS,
        Binding("g", "answer", "Answer with AI"),
        Binding("v", "saved", "Saved answers"),
    ]

    def __init__(self, workspace, config, question=""):
        super().__init__(workspace, question)
        self.config = config
        self.asked = None  # The question the listed evidence was found for.
        self.sending = None  # (cancel event, start time) while a question is out.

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

    def run(self, terms):
        self.asked = answers.plain(self.query_one("#evidence-question", Input).value)
        super().run(terms)

    def render_passages(self, highlighted=0):
        super().render_passages(highlighted)
        self.query_one("#ask-answer", Button).disabled = (
            self.sending is not None or not self.included
        )

    @on(Button.Pressed, "#ask-answer")
    def action_answer(self):
        if self.sending is not None or not self.included:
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
        root = self.workspace.resolve()
        try:
            packet = await asyncio.to_thread(answers.pack, root, question, passages)
        except Failure as exc:
            self.status(str(exc))
            return
        except PROBLEMS:
            self.status("Could not read this workspace. Nothing was sent.")
            return
        self.app.push_screen(
            ConfirmAsk(packet, self.config),
            lambda reviewed: self.after_review(reviewed, question, passages),
        )

    def after_review(self, reviewed, question, passages):
        if reviewed is None:
            self.status("Not sent. Nothing left this computer.")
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
        self.sending = cancel, monotonic()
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
            name = engines.ENGINES[self.config.runtime].name
            elapsed = int(monotonic() - self.sending[1])
            self.status(f"Asking {name}… {elapsed} s. Cancel or Esc stops it.")

    @work(thread=True, exclusive=True, group="ask-send")
    def dispatch(self, reviewed, record):
        root = self.workspace.resolve()
        outcome = None
        try:
            outcome = answers.send(root, reviewed, record)
            message = outcome.problem
        except answers.InvalidAnswer as exc:
            message = (
                f"The engine's answer did not follow the expected format ({exc}) "
                "It was not kept."
            )
        except RuntimeFailure as exc:
            message = (
                "Canceled. No answer was kept."
                if exc.code == ErrorCode.CANCELLED
                else f"{exc} No answer was kept."
            )
        except Failure as exc:
            message = f"{exc} No answer was kept."
        except PROBLEMS:
            message = "Could not complete the request. No answer was kept."
        self.app.call_from_thread(self.sent, outcome, message)

    def sent(self, outcome, message):
        self.clock.pause()
        self.sending = None
        self.busy(False)
        self.status(message or "Answer saved. Press v to see saved answers.")
        if outcome is not None:
            self.open_answer(outcome.saved, outcome.problem)

    @on(Button.Pressed, "#ask-cancel")
    def stop(self):
        if self.sending is not None:
            self.sending[0].set()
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


class ConfirmAsk(ModalScreen[answers.Reviewed | None]):
    """The one confirmation: what will be sent, to whom, and how big it is."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ConfirmAsk { align: center middle; }
    ConfirmAsk > Vertical { width: 96%; max-width: 84; height: 92%; border: round $warning; padding: 0 1; background: $surface; }
    ConfirmAsk VerticalScroll { height: 1fr; }
    ConfirmAsk #ask-title { text-style: bold; height: 1; }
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
        with Vertical():
            yield Label("Send this question and its evidence?", id="ask-title")
            with VerticalScroll():
                yield AnalysisChoice(self.config)
                yield Static("", id="ask-problem", markup=False)
                yield Static("", id="ask-details", markup=False)
                with Collapsible(title="Exactly what is sent", id="ask-exact"):
                    yield Static("", id="ask-sent", markup=False)
                yield Static(answers.DISCLOSURE, id="ask-disclosure", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="ask-cancel-review")
                yield Button(
                    "Send question", id="ask-send", variant="warning", disabled=True
                )

    def on_mount(self):
        self.query_one("#ask-cancel-review", Button).focus()

    @property
    def choice(self):
        return self.query_one(AnalysisChoice)

    @on(AnalysisChoice.Changed)
    def check(self):
        # What was shown no longer applies, so it can't be confirmed either.
        self.reviewed = None
        self.query_one("#ask-send", Button).disabled = True
        self.query_one("#ask-details", Static).update("")
        self.query_one("#ask-sent", Static).update("")
        problem = self.choice.problem()
        self.query_one("#ask-problem", Static).update(f"! {problem}" if problem else "")
        settings = self.choice.settings()
        if settings is None:
            return
        try:
            reviewed = answers.review(self.packet, settings)
        except Failure as exc:
            self.query_one("#ask-problem", Static).update(f"! {exc}")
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
            f"Request size: {reviewed.size:,} bytes, sent once, never retried\n\n"
            f"Provider: {engine.route}\n"
            f"Sign-in: {engine.sign_in}\n"
            f"Requested model: {settings.model or 'Provider default'}\n"
            f"Requested effort: {engines.effort_label(settings.reasoning_effort)}\n"
            f"{engine.terms}\n\n"
            "The question and these passages are sent; nothing else from your library. "
            "The answer is saved in this workspace."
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


def cite_line(item, freshness):
    text = Text("    ")
    text.append(f"[{item.id}] ", "bold")
    text.append(item.title)
    text.append(f" · {origin(item)}", "dim" if item.from_note else "italic yellow")
    state = FRESH[freshness]
    if state:
        text.append(f" · {state}", "bold red")
    return text


class AnswerReader(Screen):
    """An answer and its citations. Arrows or Tab move between citations; Enter opens."""

    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("tab", "next_cite", "Next citation", show=False),
        Binding("shift+tab", "previous_cite", "Previous citation", show=False),
        Binding("d", "delete", "Delete"),
    ]
    DEFAULT_CSS = """
    AnswerReader #answer-head { height: auto; max-height: 40%; padding: 0 1; }
    AnswerReader #answer-lines { height: 1fr; border: none; }
    AnswerReader #answer-status { height: auto; padding: 0 1; }
    AnswerReader .buttons { margin: 0; padding: 0 1; }
    AnswerReader .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, workspace, saved, freshness, problem=""):
        super().__init__()
        self.workspace = workspace
        self.saved = saved
        self.freshness = freshness
        self.problem = problem
        self.cites = {}  # Option id → issued ID.

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll(id="answer-head"):
            yield Static(self.heading(), markup=False)
        yield OptionList(id="answer-lines", markup=False)
        yield Static(self.problem, id="answer-status", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Back", id="answer-back")
            yield Button("Open", id="answer-open", variant="primary")
            yield Button("Delete", id="answer-delete", disabled=self.saved.id is None)
        yield Footer()

    def heading(self):
        saved, answer = self.saved, self.saved.answer
        lines = [
            f"Question: {saved.packet.question}",
            STATUS[answer.status],
            " · ".join(
                (
                    engine.name
                    if (engine := engines.ENGINES.get(saved.engine))
                    else saved.engine,
                    saved.model or "provider default model",
                    engines.effort_label(saved.effort),
                    saved.created[:16].replace("T", " "),
                )
            ),
        ]
        cited = set(answer.cited)
        stale = [i for i, f in self.freshness.items() if f is not Freshness.CURRENT]
        stale_cited = [i for i in stale if i in cited]
        if stale_cited:
            lines.append(
                f"! {len(stale_cited)} cited passage{'s' * (len(stale_cited) != 1)} "
                "changed or are gone since this answer. They are marked below."
            )
        if answer.unverified:
            count = len(answer.unverified)
            lines.append(
                f"! {count} statement{'s' * (count != 1)} cite passages that were not "
                "provided, or none: listed apart under Unverified."
            )
        lines += [f"! {notice}" for notice in answer.notices]
        lines.append(answers.DISCLOSURE)
        return "\n".join(lines)

    def on_mount(self):
        self.fill()
        self.query_one("#answer-lines").focus()

    def fill(self):
        answer = self.saved.answer
        listing = self.query_one("#answer-lines", OptionList)
        listing.clear_options()
        self.cites = {}
        options = []

        def note(text, style=""):
            options.append(Option(Text(text, style), disabled=True))

        def statement(claim, prefix=""):
            body = Text(prefix)
            body.append(claim.text)
            body.append(f"\n    {SUPPORT[claim.support]}", "dim")
            if claim.problem:
                body.append(f" · Unverified: {claim.problem}", "bold red")
            options.append(Option(body, disabled=True))
            for cite in claim.cites:
                self.cite(options, cite)

        verified = [c for c in answer.summary if c.verified]
        if verified:
            note("Summary", "bold underline")
            for claim in verified:
                statement(claim, "• ")
        points = [c for c in answer.points if c.verified]
        if points:
            note("Points", "bold underline")
            for claim in points:
                statement(claim, "• ")
        conflicts = [c for c in answer.conflicts if c.verified]
        if conflicts:
            note("Disagreements", "bold underline")
            for conflict in conflicts:
                note(f"• {conflict.text}" if conflict.text else "•")
                for side in conflict.sides:
                    statement(side, "  – ")
        if answer.gaps:
            note("Not covered by the evidence", "bold underline")
            for gap in answer.gaps:
                note(f"• {gap}")
        unverified = answer.unverified
        if unverified:
            note("Unverified: references don't hold", "bold underline red")
            for found in unverified:
                if isinstance(found, answers.Conflict):
                    note(f"• Disagreement: {found.text} · {found.problem}", "red")
                    for side in found.sides:
                        statement(side, "  – ")
                else:
                    statement(found, "• ")
        if not (verified or points or conflicts or answer.gaps or unverified):
            note("The answer has no statements.", "dim")
        note("All evidence sent", "bold underline")
        for item in self.saved.packet.items:
            self.cite(options, item.id)
        listing.add_options(options)
        first = next((i for i, o in enumerate(options) if not o.disabled), None)
        if first is not None:
            listing.highlighted = first

    def cite(self, options, cite):
        item = self.saved.packet.item(cite)
        if item is None:
            return
        option_id = f"cite-{len(self.cites)}"
        self.cites[option_id] = cite
        options.append(
            Option(
                cite_line(item, self.freshness.get(cite, Freshness.CURRENT)), option_id
            )
        )

    def status(self, text):
        self.query_one("#answer-status", Static).update(text)

    def selected(self):
        listing = self.query_one("#answer-lines", OptionList)
        if listing.highlighted is None:
            return None
        option = listing.get_option_at_index(listing.highlighted)
        return self.cites.get(option.id)

    def move(self, step):
        listing = self.query_one("#answer-lines", OptionList)
        count = listing.option_count
        start = listing.highlighted if listing.highlighted is not None else -1
        for offset in range(1, count + 1):
            index = (start + step * offset) % count
            if not listing.get_option_at_index(index).disabled:
                listing.highlighted = index
                return

    def action_next_cite(self):
        self.move(1)

    def action_previous_cite(self):
        self.move(-1)

    @on(OptionList.OptionSelected, "#answer-lines")
    @on(Button.Pressed, "#answer-open")
    def open_cite(self):
        cite = self.selected()
        if cite is None:
            return
        item = self.saved.packet.item(cite)
        state = self.freshness.get(cite, Freshness.CURRENT)
        if state is Freshness.MISSING:
            self.status(
                f"{cite} is no longer in your library. Nothing else was opened."
            )
            return
        root = self.workspace.resolve()
        if isinstance(item.ref, NoteRef):
            path = answers.note_file(root, item.ref)
            ordinal = answers.note_ordinal(root, item.ref)
            reader = NoteReader(self.workspace, path, item.ref.section, ordinal)
        else:
            reader = TranscriptReader(self.workspace, item.source_id, item.ref.first)
        if state is Freshness.CHANGED:
            self.status(
                f"{cite} changed since this answer. Opening what it cited then."
            )
        self.app.push_screen(reader)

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
            answers.delete(self.workspace.resolve(), self.saved.id)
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
            yield Button("Open", id="saved-open", variant="primary")
            yield Button("Delete", id="saved-delete")
        yield Footer()

    def on_mount(self):
        self.load()

    def status(self, text):
        self.query_one("#saved-status", Static).update(text)

    @work(exclusive=True, group="saved")
    async def load(self, highlighted=0):
        try:
            self.listed, damaged = await asyncio.to_thread(
                answers.recent, self.workspace.resolve()
            )
        except (Failure, OSError) as exc:
            self.listed, damaged = (), 0
            self.status(f"Could not read saved answers: {exc}")
        else:
            text = (
                f"{len(self.listed)} saved answer{'s' * (len(self.listed) != 1)}. "
                "Opening one sends nothing."
                if self.listed
                else "No saved answers yet. Ask a question with a for one."
            )
            if damaged:
                text += f" {damaged} could not be read and are not listed."
            self.status(text)
        listing = self.query_one("#saved-list", OptionList)
        listing.clear_options()
        listing.add_options(
            Option(Text(f"{x.created[:16].replace('T', ' ')}  {x.question}"), x.id)
            for x in self.listed
        )
        if self.listed:
            listing.highlighted = min(highlighted, len(self.listed) - 1)
            listing.focus()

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
        root = self.workspace.resolve()

        def load():
            saved = answers.read(root, answer_id)
            return saved, answers.freshness(root, saved.packet)

        try:
            saved, freshness = await asyncio.to_thread(load)
        except Failure as exc:
            self.status(str(exc))
            self.load()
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
            answers.delete(self.workspace.resolve(), answer_id)
        except (Failure, OSError) as exc:
            self.status(f"Could not delete it: {exc}")
        self.load(index)

    @on(Button.Pressed, "#saved-back")
    def action_back(self):
        self.dismiss()
