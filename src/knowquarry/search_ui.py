"""Search the whole library and open a result where it matches."""

import asyncio
import sqlite3
import threading
from datetime import date
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, OptionList, Select, Static
from textual.widgets.option_list import Option

from . import search
from .archive import Failure
from .notes_ui import NoteReader
from .search import Scope
from .transcript_ui import TranscriptReader

ANY = ""
LIMIT = 50


def result_text(scope, hit, match, first):
    """One selectable match. A source's first match also carries its title."""
    text = Text()
    if first:
        text.append(hit.title, "bold")
        text.append(f"\n{search.details(scope, hit)}", "dim")
    if match is None:
        return text.append("\n  Title matches", "dim")
    if first:
        text.append("\n")
    text.append(f"  {search.place(match)}  ", "dim")
    for piece, matching in match.snippet:
        text.append(piece, "bold underline" if matching else "")
    return text


class SearchScreen(Screen):
    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("slash", "query", "New search", key_display="/"),
    ]
    DEFAULT_CSS = """
    SearchScreen #search-filters, SearchScreen #search-dates { height: 1; padding: 0 1; }
    SearchScreen #search-filters Select { width: 1fr; }
    SearchScreen #search-dates Input { width: 1fr; }
    SearchScreen #search-status { height: auto; max-height: 4; padding: 0 1; }
    SearchScreen #search-results { height: 1fr; border: none; }
    SearchScreen #search-actions { height: auto; padding: 0 1; }
    SearchScreen #search-actions Button { width: auto; min-width: 0; margin-right: 1; }
    SearchScreen #search-actions #search-other { width: 13; }
    """

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.cancel = threading.Event()
        self.step = None
        self.scope = Scope.NOTES  # The scope of the results on screen.
        self.matches = {}

    def compose(self) -> ComposeResult:
        yield Header()
        yield Input(placeholder="Search your library (Enter)", id="search-query")
        with Horizontal(id="search-filters"):
            yield Select(
                [("Learning notes", Scope.NOTES), ("Transcripts", Scope.TRANSCRIPTS)],
                value=Scope.NOTES,
                allow_blank=False,
                compact=True,
                id="search-scope",
            )
            yield Select(
                [("All channels", ANY)],
                value=ANY,
                allow_blank=False,
                compact=True,
                id="search-channel",
            )
        with Horizontal(id="search-dates"):
            yield Input(placeholder="From YYYY-MM-DD", compact=True, id="search-from")
            yield Input(placeholder="To YYYY-MM-DD", compact=True, id="search-to")
        yield Static("", id="search-status", markup=False)
        yield OptionList(id="search-results", markup=False)
        with Horizontal(id="search-actions"):
            yield Button("Back", id="search-back")
            yield Button("Open", id="search-open", variant="primary", disabled=True)
            yield Button("Evidence", id="search-other", disabled=True)
        yield Footer()

    def on_mount(self):
        self.query_one("#search-query").focus()
        self.ticker = self.set_interval(0.2, self.show_progress, pause=True)
        self.run_search()  # Prepares the index and the channel list.

    def on_unmount(self):
        self.cancel.set()

    def status(self, text):
        self.query_one("#search-status", Static).update(text)

    def show_progress(self):
        if self.step is not None:
            done, total = self.step
            self.status(f"Preparing search… {done} of {total}")

    def _date(self, selector):
        value = self.query_one(selector, Input).value.strip()
        return date.fromisoformat(value) if value else None

    @on(Input.Submitted)
    @on(Select.Changed)
    def run_search(self):
        self.cancel.set()  # A newer search replaces one still preparing.
        self.cancel = threading.Event()
        try:
            since, until = self._date("#search-from"), self._date("#search-to")
        except ValueError:
            self.workers.cancel_group(self, "search")
            self.ticker.pause()
            self.show_results(self.scope, search.Results())
            self.status("Use dates like 2026-12-31.")
            return
        self.find(
            Scope(self.query_one("#search-scope", Select).value),
            self.query_one("#search-query", Input).value,
            self.query_one("#search-channel", Select).value,
            since,
            until,
            self.cancel,
        )

    @work(exclusive=True, group="search")
    async def find(self, scope, query, channel, since, until, cancel):
        def report(done, total):
            if not cancel.is_set():
                self.step = done, total

        def look():
            index = self.app.search_index(self.workspace)
            results = index.search(
                scope,
                query,
                channel=channel or None,
                since=since,
                until=until,
                limit=LIMIT,
                progress=report,
                cancel=cancel,
            )
            return results, index.channels(scope)

        self.step = None
        self.ticker.resume()
        try:
            results, channels = await asyncio.to_thread(look)
        except search.Cancelled:
            return
        except Failure as exc:
            self.show_results(scope, search.Results())
            self.status(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.show_results(scope, search.Results())
            self.status("Could not search this workspace. No files were changed.")
            return
        finally:
            if cancel is self.cancel:
                self.ticker.pause()
        self.show_channels(channels, channel)
        self.show_results(scope, results)
        lines = [search.summary(scope, results), *search.notices(scope, results)]
        if scope is Scope.NOTES and not results.hits and not results.hint:
            lines[0] += " Try Transcripts to search everything you have collected."
        self.status("\n".join(lines))

    def show_channels(self, channels, chosen):
        if chosen and chosen not in channels:
            channels = [chosen, *channels]  # Keep the filter when the scope changes.
        control = self.query_one("#search-channel", Select)
        with control.prevent(Select.Changed):
            control.set_options(
                [("All channels", ANY), *((Text(name), name) for name in channels)]
            )
            control.value = chosen

    def show_results(self, scope, results):
        self.scope = scope
        self.matches = {}
        options = []
        apart = False
        for hit in results.hits:
            if not hit.together and not apart:
                options.append(Option(Text(search.APART, "bold italic"), disabled=True))
                apart = True
            for i, match in enumerate(hit.matches or (None,)):
                name = f"match-{len(self.matches)}"
                self.matches[name] = hit, match
                options.append(Option(result_text(scope, hit, match, i == 0), id=name))
        listing = self.query_one("#search-results", OptionList)
        listing.clear_options()
        listing.add_options(options)
        self.query_one("#search-other", Button).label = (
            "Evidence" if scope is Scope.NOTES else "Open note"
        )
        self.update_buttons()
        if self.matches:
            listing.highlighted = listing.get_option_index("match-0")
            if self.focused is self.query_one("#search-query"):
                listing.focus()

    def selection(self):
        option = self.query_one("#search-results", OptionList).highlighted_option
        return self.matches.get(option.id) if option else None

    @on(OptionList.OptionHighlighted)
    def update_buttons(self):
        chosen = self.selection()
        self.query_one("#search-open", Button).disabled = chosen is None
        self.query_one("#search-other", Button).disabled = (
            chosen is None or chosen[0].note is None
        )

    @on(OptionList.OptionSelected)
    @on(Button.Pressed, "#search-open")
    def open_match(self):
        self.open(self.scope is Scope.NOTES)

    @on(Button.Pressed, "#search-other")
    def open_other(self):
        self.open(self.scope is not Scope.NOTES)

    def open(self, as_note):
        chosen = self.selection()
        if chosen is None:
            return
        hit, match = chosen
        if as_note:
            reader = NoteReader(self.workspace, hit.note, match and match.section)
        else:
            segment = match.segments[0] if match else None
            reader = TranscriptReader(self.workspace, hit.source_id, segment)
        self.app.push_screen(reader)

    def action_query(self):
        self.query_one("#search-query").focus()

    @on(Button.Pressed, "#search-back")
    def action_back(self):
        self.dismiss()
