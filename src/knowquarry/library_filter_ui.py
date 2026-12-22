"""The Library's filter and sort dialog. It only chooses; the Library applies the result."""

from dataclasses import replace
from datetime import date
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from .library_filter import (
    ALL,
    DATE_LABELS,
    SORT_LABELS,
    Dates,
    LibraryFilter,
    Notes,
    Sort,
    channel_options,
    note_options,
    tag_options,
)

CLEARED = "clear"


def parse_day(text, end=False):
    """A day, a month (2026-03) or a year (2026). A partial date covers its whole span."""
    text = text.strip()
    if not text:
        return None
    parts = text.split("-")
    try:
        if len(parts) == 1 and len(text) == 4:
            year = int(text)
            return date(year, 12, 31) if end else date(year, 1, 1)
        if len(parts) == 2 and len(parts[0]) == 4:
            year, month = int(parts[0]), int(parts[1])
            if not end:
                return date(year, month, 1)
            following = date(year + month // 12, month % 12 + 1, 1)
            return date.fromordinal(following.toordinal() - 1)
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"Use a date such as 2026-03-15, 2026-03 or 2026, not {text!r}."
        ) from None


class FilterLibrary(ModalScreen[LibraryFilter | None]):
    """Channel, tag, note status, dates and order. Language stays on the Library screen."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    FilterLibrary { align: center middle; }
    FilterLibrary > VerticalScroll {
        width: 64; max-width: 100%; height: auto; max-height: 100%;
        border: round $accent; background: $surface; padding: 0 1;
    }
    FilterLibrary Label { margin-top: 1; }
    FilterLibrary #filter-range { height: auto; }
    FilterLibrary #filter-range Input { width: 1fr; }
    FilterLibrary #filter-problem { color: $error; height: auto; }
    FilterLibrary .buttons { height: auto; margin-top: 1; }
    FilterLibrary .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, sources, chosen, note_for):
        super().__init__()
        self.sources = sources
        self.chosen = chosen
        self.note_for = note_for

    def compose(self) -> ComposeResult:
        chosen = self.chosen
        channels = channel_options(self.sources)
        with VerticalScroll():
            yield Label("Filter and sort the Library", classes="title")
            yield Label("Channel")
            yield Select(
                # As written by the publisher: brackets in a name are not markup.
                [(Text(label), name) for label, name in channels],
                value=chosen.channel
                if chosen.channel in dict(map(reversed, channels))
                else ALL,
                allow_blank=False,
                id="filter-channel",
            )
            tags = tag_options(self.sources)
            if len(tags) > 1:
                yield Label("Tag")
                yield Select(
                    # As typed: a name such as "[red]" is not markup.
                    [(Text(label), value) for label, value in tags],
                    value=chosen.tag
                    if chosen.tag in dict(map(reversed, tags))
                    else ALL,
                    allow_blank=False,
                    id="filter-tag",
                )
            yield Label("Learning note")
            yield Select(
                note_options(self.sources, self.note_for),
                value=chosen.notes,
                allow_blank=False,
                id="filter-notes",
            )
            yield Label("Publication date")
            yield Select(
                [(label, value) for value, label in DATE_LABELS.items()],
                value=chosen.dates,
                allow_blank=False,
                id="filter-dates",
            )
            with Horizontal(id="filter-range"):
                yield Input(
                    chosen.since.isoformat() if chosen.since else "",
                    placeholder="From, e.g. 2026-01",
                    id="filter-since",
                )
                yield Input(
                    chosen.until.isoformat() if chosen.until else "",
                    placeholder="To, e.g. 2026",
                    id="filter-until",
                )
            yield Label("Order")
            yield Select(
                [(label, value) for value, label in SORT_LABELS.items()],
                value=chosen.sort,
                allow_blank=False,
                id="filter-sort",
            )
            yield Static("", id="filter-problem", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Apply", id="filter-apply", variant="primary")
                yield Button("Clear all", id="filter-clear")
                yield Button("Cancel", id="filter-cancel")

    def on_mount(self):
        self.show_range()

    @on(Select.Changed, "#filter-dates")
    def show_range(self):
        ranged = self.query_one("#filter-dates", Select).value == Dates.RANGE
        self.query_one("#filter-range").display = ranged
        if not ranged:
            self.query_one("#filter-problem", Static).update("")

    def result(self):
        dates = Dates(self.query_one("#filter-dates", Select).value)
        since = until = None
        if dates is Dates.RANGE:
            since = parse_day(self.query_one("#filter-since", Input).value)
            until = parse_day(self.query_one("#filter-until", Input).value, end=True)
            if since is None and until is None:
                raise ValueError("Enter a start date, an end date, or both.")
            if since and until and since > until:
                raise ValueError("The start date is after the end date.")
        tag = self.query("#filter-tag")
        return replace(
            self.chosen,
            tag=tag.first(Select).value if tag else ALL,
            channel=self.query_one("#filter-channel", Select).value,
            notes=Notes(self.query_one("#filter-notes", Select).value),
            dates=dates,
            since=since,
            until=until,
            sort=Sort(self.query_one("#filter-sort", Select).value),
        )

    @on(Input.Submitted)
    @on(Button.Pressed, "#filter-apply")
    def apply(self):
        try:
            chosen = self.result()
        except ValueError as exc:
            self.query_one("#filter-problem", Static).update(str(exc))
            return
        self.dismiss(chosen)

    @on(Button.Pressed, "#filter-clear")
    def clear(self):
        # Language has its own control on the Library screen, and is cleared there too.
        self.dismiss(LibraryFilter())

    @on(Button.Pressed, "#filter-cancel")
    def action_cancel(self):
        self.dismiss(None)
