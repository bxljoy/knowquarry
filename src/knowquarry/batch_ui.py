"""Choose, review, follow and continue a batch of analyses.

The batch itself runs in one app-level worker, so these screens can be left and
reopened while it works. They only show its saved state and ask it to stop.
"""

import asyncio
from time import monotonic
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Label,
    OptionList,
    Select,
    Static,
)
from textual.widgets.option_list import Option

from . import batch, engines, services
from .analysis_ui import AnalysisChoice
from .archive import Failure
from .batch import MAX_ITEMS, BatchState, ItemState
from .library_manage_ui import CheckList, title_text
from .notes_ui import NoteReader

ANY = ""
NEW = "new"
PROBLEMS = (Failure, OSError, ValueError, RuntimeError, KeyError, TypeError)
LABELS = {
    ItemState.PENDING: "Not started",
    ItemState.RUNNING: "Analyzing",
    ItemState.COMPLETED: "Completed",
    ItemState.CACHED: "Had a note",
    ItemState.FAILED: "Failed",
    ItemState.SKIPPED: "Skipped",
    ItemState.CANCELED: "Canceled",
}


POLICIES = {
    batch.Policy.MISSING: "Analyze transcripts without learning notes",
    batch.Policy.CURRENT: "Analyze with current settings",
}


def counted(number, noun="transcript"):
    return f"{number} {noun}{'' if number == 1 else 's'}"


def duration(seconds):
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def position(current):
    """How far a batch is, counting the transcript being analyzed."""
    waiting = current.count(ItemState.PENDING)
    return len(current.items) - waiting, len(current.items)


def brief(current):
    """One line for other screens, or nothing."""
    if current is None or not current.open:
        return ""
    if current.state is BatchState.RUNNING:
        done, total = position(current)
        return f"Batch: analyzing {done} of {total}"
    left = current.count(ItemState.PENDING)
    return f"Batch paused, {left} not started. {current.reason}"


class BatchChanged(Message):
    """The running batch saved a step or ended."""


class Session:
    """The batch this app is running or ran last."""

    def __init__(self, workspace, reviewed):
        self.workspace = workspace
        self.reviewed = reviewed
        self.control = batch.Control()
        self.batch = None
        self.seen = self.started = monotonic()
        self.running = True
        self.stopping = False
        self.error = ""
        self.quit_after = False

    def update(self, current):
        self.batch, self.seen = current, monotonic()

    @property
    def elapsed(self):
        saved = self.batch.elapsed_s if self.batch else 0
        return saved + (monotonic() - self.seen if self.running else 0)


class Ask(ModalScreen[str | None]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    Ask { align: center middle; }
    Ask > Vertical { width: 90%; max-width: 64; height: auto; max-height: 95%; border: round $warning; padding: 0 1; background: $surface; }
    Ask Button { width: 1fr; }
    Ask #ask-text { margin-bottom: 1; }
    """

    def __init__(self, title, text, choices, keep):
        super().__init__()
        self.heading, self.text, self.choices, self.keep = title, text, choices, keep

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.heading, classes="title")
            yield Static(self.text, id="ask-text", markup=False)
            for choice, label in self.choices:
                yield Button(label, id=f"ask-{choice}")
            yield Button(self.keep, id="ask-keep")

    def on_mount(self):
        self.query_one("#ask-keep").focus()

    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed)
    def choose(self, event):
        choice = event.button.id.removeprefix("ask-")
        self.dismiss(None if choice == "keep" else choice)


class ChooseBatch(ModalScreen[tuple[str, ...]]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ChooseBatch { align: center middle; }
    ChooseBatch > Vertical { width: 96%; max-width: 100; height: 95%; border: round $accent; padding: 0 1; background: $surface; }
    ChooseBatch Horizontal { height: auto; }
    ChooseBatch Horizontal > * { width: 1fr; min-width: 0; }
    ChooseBatch #choose-title { text-style: bold; height: 1; }
    ChooseBatch #choose-count { height: 1; }
    ChooseBatch #choose-list { height: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }
    """

    def __init__(self, candidates):
        super().__init__()
        self.candidates = candidates
        self.selected = set()
        self.shown = []

    def compose(self) -> ComposeResult:
        fresh = sum(not c.analyzed for c in self.candidates)
        channels = sorted(
            {c.channel for c in self.candidates if c.channel}, key=str.casefold
        )
        with Vertical():
            yield Label("Analyze several transcripts", id="choose-title")
            with Horizontal():
                yield Select(
                    [
                        (f"Without a note ({fresh})", NEW),
                        (f"All transcripts ({len(self.candidates)})", ANY),
                    ],
                    value=NEW,
                    allow_blank=False,
                    compact=True,
                    id="choose-show",
                )
                yield Select(
                    [("All channels", ANY), *((Text(name), name) for name in channels)],
                    value=ANY,
                    allow_blank=False,
                    compact=True,
                    id="choose-channel",
                )
            with Horizontal():
                yield Button("Select visible", id="choose-visible")
                yield Button("Clear selection", id="choose-clear")
            yield Static("", id="choose-count", markup=False)
            yield CheckList(id="choose-list", markup=False, compact=True)
            with Horizontal():
                yield Button("Cancel", id="choose-cancel")
                yield Button("Review batch", id="choose-review", variant="primary")

    def on_mount(self):
        self.filter_list()
        self.query_one(CheckList).focus()

    def _prompt(self, candidate):
        marker = "[✓]" if candidate.source.source_id in self.selected else "[ ]"
        line = Text(f"{marker} {title_text(candidate.source.title)}")
        if candidate.analyzed:
            line.append("  has a note", "italic")
        if candidate.channel:
            line.append(f"  {title_text(candidate.channel)}", "dim")
        return line

    @on(Select.Changed)
    def filter_list(self):
        show = self.query_one("#choose-show", Select).value
        channel = self.query_one("#choose-channel", Select).value
        self.shown = [
            c
            for c in self.candidates
            if (show == ANY or not c.analyzed) and channel in (ANY, c.channel)
        ]
        listing = self.query_one(CheckList)
        listing.clear_options().add_options(
            Option(self._prompt(c), id=c.source.source_id) for c in self.shown
        )
        if self.shown:
            listing.highlighted = 0
        self.update_count()

    def update_count(self, note=""):
        hidden = len(self.selected - {c.source.source_id for c in self.shown})
        text = f"{len(self.selected)} of at most {MAX_ITEMS} selected"
        if hidden:
            text += f" · {hidden} hidden by the filter"
        self.query_one("#choose-count", Static).update(note or text)
        self.query_one("#choose-review", Button).disabled = not self.selected
        self.query_one("#choose-clear", Button).disabled = not self.selected
        self.query_one("#choose-visible", Button).disabled = not self.shown

    def redraw(self, note=""):
        listing = self.query_one(CheckList)
        for candidate in self.shown:
            listing.replace_option_prompt(
                candidate.source.source_id, self._prompt(candidate)
            )
        self.update_count(note)

    @on(OptionList.OptionSelected, "#choose-list")
    def toggle(self, event):
        if event.option_id in self.selected:
            self.selected.remove(event.option_id)
        elif len(self.selected) < MAX_ITEMS:
            self.selected.add(event.option_id)
        else:
            self.redraw(f"A batch holds at most {MAX_ITEMS} transcripts.")
            return
        self.redraw()

    @on(Button.Pressed, "#choose-visible")
    def select_visible(self):
        waiting = [c.source.source_id for c in self.shown]
        waiting = [sid for sid in waiting if sid not in self.selected]
        room = MAX_ITEMS - len(self.selected)
        self.selected.update(waiting[:room])
        left = len(waiting) - room
        self.redraw(
            f"{MAX_ITEMS} selected, the most for one batch. {left} left out."
            if left > 0
            else ""
        )

    @on(Button.Pressed, "#choose-clear")
    def clear(self):
        self.selected.clear()
        self.redraw()

    @on(Button.Pressed, "#choose-cancel")
    def action_cancel(self):
        self.dismiss(())

    @on(Button.Pressed, "#choose-review")
    def review(self):
        self.dismiss(
            tuple(
                c.source.source_id
                for c in self.candidates
                if c.source.source_id in self.selected
            )
        )


class ReviewBatch(ModalScreen[batch.Review | None]):
    """Show exactly what a confirmation covers, for a new or a continued batch."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ReviewBatch { align: center middle; }
    ReviewBatch > Vertical { width: 96%; max-width: 92; height: 95%; border: round $warning; padding: 0 1; background: $surface; }
    ReviewBatch VerticalScroll { height: 1fr; }
    ReviewBatch Horizontal { height: auto; }
    ReviewBatch Horizontal Button { width: 1fr; min-width: 0; }
    ReviewBatch #review-title { text-style: bold; height: 1; }
    ReviewBatch #review-status { height: auto; max-height: 3; }
    """

    def __init__(self, config, ids=(), paused=None):
        super().__init__()
        self.config, self.ids, self.paused = config, ids, paused
        self.reviewed = None
        self.readiness = None  # Of a paused batch's own engine.

    def compose(self) -> ComposeResult:
        new = self.paused is None
        with Vertical():
            yield Label(
                "Review this batch" if new else "Review before continuing",
                id="review-title",
            )
            yield Static("Checking the transcripts…", id="review-status", markup=False)
            with VerticalScroll(id="review-scroll"):
                if new:
                    yield Select(
                        [(label, policy) for policy, label in POLICIES.items()],
                        value=batch.Policy.MISSING,
                        allow_blank=False,
                        compact=True,
                        id="review-policy",
                    )
                    yield AnalysisChoice(self.config)
                elif again := self.paused.count(*batch.UNFINISHED):
                    yield Checkbox(
                        f"Also send {counted(again)} again that failed or stopped",
                        id="review-retry",
                    )
                yield Static("", id="review-details", markup=False)
            with Horizontal():
                yield Button("Cancel", id="review-cancel")
                yield Button("Check again", id="review-again")
                yield Button("Send", id="review-send", variant="warning", disabled=True)

    def on_mount(self):
        self.query_one("#review-cancel").focus()
        self.query_one("#review-again").display = False
        if self.paused is not None:
            self.check_engine()

    @work
    async def check_engine(self):
        # A paused batch keeps the engine it was reviewed with.
        again = self.query_one("#review-again")
        again.display = False
        self.readiness = await asyncio.to_thread(
            self.app.probes.readiness, self.paused.settings.provider
        )
        again.display = not self.readiness.ready
        self.check()

    @on(Button.Pressed, "#review-again")
    def check_engine_again(self):
        self.readiness = None
        self.check_engine()
        self.check()

    @property
    def choice(self):
        return self.query_one(AnalysisChoice)

    def settings(self):
        """The settings to review with, or None while they are not settled."""
        if self.paused is None:
            return self.choice.settings()
        return self.paused.settings if self.readiness else None

    def engine_problem(self):
        if self.paused is None:
            return self.choice.problem()
        if self.readiness is None:
            return "Checking the transcripts…"
        return "" if self.readiness.ready else f"Nothing can be sent. {self.readiness}"

    @on(AnalysisChoice.Changed)
    @on(Select.Changed, "#review-policy")
    @on(Checkbox.Changed)
    def check(self):
        # What was shown no longer applies, so it can't be confirmed either.
        self.reviewed = None
        self.query_one("#review-send", Button).disabled = True
        self.query_one("#review-details", Static).update("")
        self.workers.cancel_group(self, "review")
        settings = self.settings()
        if settings is None:
            self.status(self.engine_problem())
            return
        retry = bool(self.query("#review-retry")) and (
            self.query_one("#review-retry", Checkbox).value
        )
        self.prepare(settings, retry)

    @work(exclusive=True, group="review")
    async def prepare(self, settings, retry):
        self.status("Checking the transcripts…")
        workspace = self.config.workspace
        try:
            if self.paused is None:
                policy = self.query_one("#review-policy", Select).value
                found = await asyncio.to_thread(
                    batch.review, workspace, self.ids, settings, policy
                )
            else:
                found = await asyncio.to_thread(
                    batch.review_again, workspace, self.paused, retry=retry
                )
        except PROBLEMS as exc:
            self.query_one("#review-details", Static).update("")
            self.status(
                str(exc)
                if isinstance(exc, Failure)
                else "Could not read the workspace."
            )
            return
        try:
            past = await asyncio.to_thread(
                batch.past_usage, workspace, settings.provider
            )
        except PROBLEMS:
            past = None  # Optional information.
        self.show(found, past)

    def status(self, text):
        self.query_one("#review-status", Static).update(text)

    def show(self, found, past):
        self.reviewed = found
        number = len(found.send)
        button = self.query_one("#review-send", Button)
        button.label = f"Send {counted(number)}" if number else "Send"
        button.disabled = not number
        unavailable = engines.ENGINES[found.settings.provider].unavailable
        if number and unavailable:
            self.status(
                f"This batch can't continue. {unavailable} "
                "Finished notes are kept. Discard the batch to start another."
            )
            button.disabled = True
        elif number and (problem := self.engine_problem()):
            self.status(problem)
            button.disabled = True
        elif number:
            self.status(f"Nothing is sent until you choose Send {counted(number)}.")
        elif self.paused is not None and found.items:
            self.status("Nothing needs to be sent. You can finish this batch.")
            button.label = "Finish batch"
            button.disabled = False
        elif self.paused is not None:
            self.status("Only failed or stopped transcripts are left.")
        elif found.has_note:
            self.status(
                "Nothing needs to be sent. To add notes made with the settings below, "
                f"choose “{POLICIES[batch.Policy.CURRENT]}”."
            )
        else:
            self.status("Nothing needs to be sent.")
        self.query_one("#review-details", Static).update(
            self.details(found, past, unavailable)
        )

    def details(self, found, past, blocked):
        chosen = found.settings
        number = 0 if blocked else len(found.send)
        parts = []
        if number:  # What is disclosed and billed comes before a long list of titles.
            parts.append(
                f"The text and caption details of {counted(number)} will be sent, one "
                f"at a time. {engines.ENGINES[chosen.provider].terms}"
            )
        parts.append(engines.requested(chosen))
        if self.paused is not None and self.differs(chosen):
            parts.append(
                "Your Settings have changed since this batch started. It continues with "
                "the settings above. To use the new ones, discard it and start another."
            )
        for title, items in (
            ("Can't be sent" if blocked else "Will be sent", found.send),
            ("Already has a matching note, not sent", found.cached),
            ("Has a note made with other settings, not sent", found.has_note),
            ("Cannot be analyzed, not sent", found.excluded),
        ):
            if items:
                lines = [f"{title} ({len(items)})"]
                for item in items:
                    line = f"• {title_text(item.title)}"
                    if item.outcome == "excluded":
                        line += f" — {item.reason}"
                    elif item.outcome == "send" and item.noted:
                        line += " — has a note made with other settings"
                    lines.append(line)
                parts.append("\n".join(lines))
        if number:
            parts.append(
                "The batch stops at the first usage limit or provider problem. "
                "Nothing is retried automatically."
            )
        if past and not blocked:
            usage = f"Earlier runs here took {duration(past.seconds)}"
            if past.input_tokens is not None:
                usage += f" and {past.input_tokens:,} input tokens"
            parts.append(
                f"{usage} each (median of {counted(past.runs, 'run')}). "
                "This is not a prediction."
            )
        return "\n\n".join(parts)

    def differs(self, chosen):
        cfg = self.config
        if cfg.reasoning_effort is not None:
            own = cfg.reasoning_effort
            own = None if own == engines.PROVIDER_DEFAULT else own
            if own != chosen.reasoning_effort:
                return True
        return (cfg.runtime, cfg.model, cfg.profile, cfg.output_language) != (
            chosen.provider,
            chosen.model,
            chosen.profile,
            chosen.output_language,
        )

    @on(Button.Pressed, "#review-cancel")
    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#review-send")
    def confirm(self):
        # Only exactly what is shown, even if a choice has just changed.
        found = self.reviewed
        if (
            found is None
            or self.query_one("#review-send", Button).disabled
            or found.settings != self.settings()
        ):
            return
        if self.paused is None and (
            found.policy != self.query_one("#review-policy", Select).value
        ):
            return
        self.dismiss(found)


class BatchScreen(Screen):
    """Follow the running batch, or continue or discard a paused one."""

    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("slash", "app.search", "Search", key_display="/"),
    ]
    DEFAULT_CSS = """
    BatchScreen > Vertical { padding: 0 1; }
    BatchScreen #batch-summary { height: auto; max-height: 7; }
    BatchScreen #batch-summary.short { max-height: 5; }
    BatchScreen #batch-notice { height: auto; }
    BatchScreen DataTable { height: 1fr; overflow-x: hidden; }
    BatchScreen #batch-detail { height: auto; max-height: 2; }
    BatchScreen #batch-actions { height: auto; }
    BatchScreen #batch-actions Button { width: auto; min-width: 0; margin-right: 1; }
    """

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.batch = None
        self.elsewhere = False
        self.titles = {}
        self.message = ""
        self.read = None  # What the list on screen was drawn from.

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            yield Static("", id="batch-summary", markup=False)
            yield Static("", id="batch-notice", markup=False)
            yield DataTable(id="batch-items", cursor_type="row")
            yield Static("", id="batch-detail", markup=False)
            with Horizontal(id="batch-actions"):
                yield Button("Back", id="batch-back")
                yield Button("Open note", id="batch-open")
                yield Button("Stop…", id="batch-stop", variant="warning")
                yield Button("Continue…", id="batch-continue", variant="primary")
                yield Button("Discard rest", id="batch-discard")
        yield Footer()

    def on_mount(self):
        try:
            sources = services.list_sources(self.config.workspace)
        except PROBLEMS:
            sources = []
        self.titles = {s.source_id: title_text(s.title) for s in sources}
        self.batch_changed()
        self.query_one(DataTable).focus()
        self.set_interval(1, self.tick)

    def on_resize(self):
        if self.batch is not None:
            self.show_items()

    @property
    def session(self):
        return self.app.batch_for(self.config.workspace)

    @property
    def running(self):
        return self.session is not None and self.session.running

    def latest(self):
        session = self.session
        if session is None:
            return None
        current = session.batch
        return current and (current.id, current.revision), session.running

    def tick(self):
        if self.read != self.latest():
            self.batch_changed()
        elif self.running:
            self.show_summary()
        elif self.elsewhere:
            self.batch_changed()

    def batch_changed(self):
        """Read the current state again: from this app's batch, or from disk."""
        self.elsewhere = False
        self.read = self.latest()
        if self.running:
            self.batch = self.session.batch
        else:
            finished = self.session.batch if self.session else None
            try:
                found = batch.saved(self.config.workspace)
                self.batch, self.elsewhere = found.batch or finished, found.elsewhere
            except PROBLEMS:
                self.batch = finished
                self.message = "The saved batch could not be read."
        self.show_items()
        self.show_summary()

    def show_items(self):
        table = self.query_one(DataTable)
        row = table.cursor_row
        table.clear(columns=True)
        width = max(10, self.size.width - 11 - 2 - 4 - 2)
        table.add_column("State", width=11)
        table.add_column("Transcript", width=width)
        for item in self.batch.items if self.batch else ():
            title = Text(self.title_of(item))
            title.truncate(width, overflow="ellipsis")
            table.add_row(LABELS[item.state], title, key=item.source_id)
        if table.row_count:
            table.move_cursor(row=min(max(row, 0), table.row_count - 1))
        self.update_buttons()

    def title_of(self, item):
        return self.titles.get(
            item.source_id, f"Unavailable transcript ({item.source_id[6:18]})"
        )

    def show_summary(self):
        notice = self.session.control.notice if self.session else ""
        shown = self.query_one("#batch-notice", Static)
        shown.update(notice)
        shown.display = bool(notice)
        # The notice is always shown in full. In a small terminal, the last lines of the
        # summary make room for it, so that the list and the buttons stay on screen.
        summary = self.query_one("#batch-summary", Static)
        summary.set_class(bool(notice), "short")
        summary.update(self.summary())

    def summary(self):
        current, session = self.batch, self.session
        error = (session.error if session else "") or self.message
        if current is None:
            return error or ("Starting…" if self.running else "There is no batch here.")
        done, total = position(current)
        lines = []
        if current.state is BatchState.RUNNING and self.elsewhere:
            lines.append("Another KnowQuarry window is running this batch.")
        elif current.state is BatchState.RUNNING:
            lines.append(f"Analyzing {done} of {total}")
            if current.current:
                lines[0] += f": {self.title_of(current.current)}"
            if session and session.stopping:
                lines.append("Stopping after this transcript…")
        elif current.state is BatchState.PAUSED:
            lines.append(f"Paused. {current.reason}")
        elif current.state is BatchState.COMPLETED:
            lines.append("Batch finished.")
        else:
            lines.append("The rest of this batch was discarded.")
        counts = [
            (current.count(ItemState.COMPLETED), "completed"),
            (current.count(ItemState.CACHED), "already had a note"),
            (current.count(ItemState.FAILED), "failed"),
            (current.count(ItemState.SKIPPED), "skipped"),
            (current.count(ItemState.CANCELED), "canceled"),
            (current.count(ItemState.PENDING, ItemState.RUNNING), "remaining"),
        ]
        always = ("completed", "remaining")
        lines.append(
            " · ".join(f"{n} {word}" for n, word in counts if n or word in always)
        )
        elapsed = session.elapsed if self.running else current.elapsed_s
        if error:
            lines.append(error)
        lines.append(f"Elapsed: {duration(elapsed)}")
        return "\n".join(lines)

    def selection(self):
        row = self.query_one(DataTable).cursor_row
        items = self.batch.items if self.batch else []
        return items[row] if 0 <= row < len(items) else None

    @on(DataTable.RowHighlighted)
    def update_buttons(self):
        item, current = self.selection(), self.batch
        self.query_one("#batch-open", Button).disabled = (
            item is None or item.state not in batch.DONE
        )
        self.query_one("#batch-detail", Static).update(item.reason if item else "")
        paused = current is not None and current.state is BatchState.PAUSED
        stop = self.query_one("#batch-stop", Button)
        stop.display = self.running
        for name in ("continue", "discard"):
            self.query_one(f"#batch-{name}", Button).display = (
                paused and not self.running
            )

    @on(DataTable.RowSelected)
    @on(Button.Pressed, "#batch-open")
    def open_note(self):
        item = self.selection()
        if item is not None and item.state in batch.DONE:
            path = (
                self.config.workspace.resolve()
                / "analyses"
                / item.source_id[6:]
                / item.key
                / "learning-notes.md"
            )
            self.app.push_screen(NoteReader(self.config.workspace, path))

    @on(Button.Pressed, "#batch-stop")
    def ask_stop(self):
        self.app.push_screen(
            Ask(
                "Stop this batch?",
                "Finished notes are kept, and you can continue later. Stopping now ends "
                "the current transcript without a note; its usage may still count.",
                [("after", "Stop after this transcript"), ("now", "Stop now")],
                "Keep going",
            ),
            self.stop,
        )

    def stop(self, choice):
        if choice and self.running:
            self.app.stop_batch(now=choice == "now")
            self.show_summary()

    @on(Button.Pressed, "#batch-continue")
    def review_again(self):
        if self.batch is not None and not self.running:
            self.app.push_screen(
                ReviewBatch(self.config, paused=self.batch), self.confirmed
            )

    def confirmed(self, reviewed):
        if reviewed is not None:
            self.message = ""
            self.app.start_batch(self.config.workspace, reviewed)
            self.batch_changed()

    @on(Button.Pressed, "#batch-discard")
    def ask_discard(self):
        self.app.push_screen(
            Ask(
                "Discard the rest of this batch?",
                "Notes that were finished stay in the Library. The other transcripts "
                "can be chosen again for a new batch.",
                [("discard", "Discard the rest")],
                "Keep this batch",
            ),
            self.discard,
        )

    def discard(self, choice):
        if not choice or self.batch is None or self.running:
            return
        try:
            self.batch = batch.discard(self.config.workspace, self.batch)
        except PROBLEMS as exc:
            self.message = (
                str(exc) if isinstance(exc, Failure) else "Could not save the change."
            )
            self.batch_changed()
            return
        self.app.batch_discarded()
        self.message = ""
        self.show_items()
        self.show_summary()

    @on(Button.Pressed, "#batch-back")
    def action_back(self):
        self.dismiss()


def open_batch(app, config):
    """Go to the unfinished batch, or choose transcripts for a new one.

    False if a new one would need an AI engine and none is set up.
    """
    session = app.batch_for(config.workspace)
    if (session and session.running) or batch.saved(config.workspace).batch:
        app.push_screen(BatchScreen(config))
        return True
    if config.runtime is None:
        return False
    candidates = batch.candidates(config.workspace)

    def review(ids):
        if ids:
            app.push_screen(ReviewBatch(config, ids), start)

    def start(reviewed):
        if reviewed is not None:
            app.start_batch(config.workspace, reviewed)
            app.push_screen(BatchScreen(config))

    app.push_screen(ChooseBatch(candidates), review)
    return True
