"""Find evidence for a question in the library. No AI: it works without an engine."""

import asyncio
import sqlite3
import threading
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import evidence, search
from .archive import Failure, stamp
from .evidence import NoteRef
from .note_render import HEADINGS
from .notes_ui import NoteReader
from .transcript_ui import TranscriptReader

PREVIEW = 240  # Characters of each passage shown in the list.


def origin(passage):
    ref = passage.ref
    if isinstance(ref, NoteRef):
        heading = HEADINGS.get(ref.section, ref.section)
        kind = "outside the source" if ref.kind == "background" else ref.kind
        return f"Note · {heading} · {kind.replace('_', ' ')}"
    where = f"{ref.first}–{ref.last}" if ref.first != ref.last else ref.first
    time = f" · {stamp(ref.start_ms).split('.')[0]}" if ref.start_ms is not None else ""
    return f"Transcript, no note · {where}{time}"


def passage_text(number, passage, included):
    text = Text()
    text.append("[x] " if included else "[ ] ", "bold" if included else "dim")
    text.append(f"{number}. ")
    text.append(passage.title, "bold")
    text.append(
        f"\n    {origin(passage)}", "dim" if passage.from_note else "italic yellow"
    )
    if passage.terms:
        text.append(f" · {', '.join(passage.terms)}", "dim")
    body = " ".join(passage.text.split())
    if len(body) > PREVIEW:
        body = body[: PREVIEW - 1] + "…"
    text.append(f"\n    {body}")
    return text


class FindEvidenceScreen(Screen):
    """Ask in your words; see which notes and transcripts speak to it, and open them."""

    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("slash", "question", "New question", key_display="/"),
        Binding("space", "toggle", "Include", show=True),
    ]
    DEFAULT_CSS = """
    FindEvidenceScreen #evidence-terms { height: 1; }
    FindEvidenceScreen #evidence-status { height: auto; max-height: 4; padding: 0 1; }
    FindEvidenceScreen #evidence-passages { height: 1fr; border: none; }
    FindEvidenceScreen #evidence-actions { height: auto; padding: 0 1; }
    FindEvidenceScreen #evidence-actions Button { width: auto; min-width: 0; margin-right: 1; }
    """

    INTRO = "Find passages in your notes and transcripts. Nothing is sent anywhere."

    def __init__(self, workspace, question=""):
        super().__init__()
        self.workspace = workspace
        self.question = question
        self.cancel = threading.Event()
        self.step = None
        self.found = None
        self.excluded = set()  # Passage numbers left out by the user.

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
        yield Static(self.INTRO, id="evidence-status", markup=False)
        yield OptionList(id="evidence-passages", markup=False)
        with Horizontal(id="evidence-actions"):
            yield from self.actions()
        yield Footer()

    def actions(self):
        yield Button("Back", id="evidence-back")
        yield Button("Open", id="evidence-open", variant="primary", disabled=True)
        yield Button("Include / leave out", id="evidence-toggle", disabled=True)

    def on_mount(self):
        self.query_one("#evidence-question").focus()
        self.ticker = self.set_interval(0.2, self.show_progress, pause=True)
        if self.question:
            self.ask()

    def on_unmount(self):
        self.cancel.set()

    def status(self, text):
        self.query_one("#evidence-status", Static).update(text)

    def show_progress(self):
        if self.step is not None:
            done, total = self.step
            self.status(f"Reading your library… {done} of {total}")

    @on(Input.Submitted, "#evidence-question")
    def ask(self):
        terms = evidence.key_terms(self.query_one("#evidence-question", Input).value)
        self.query_one("#evidence-terms", Input).value = " ".join(
            f'"{term}"' if " " in term else term for term in terms
        )
        self.run(terms)

    @on(Input.Submitted, "#evidence-terms")
    def ask_terms(self):
        try:
            terms = evidence.edited_terms(
                self.query_one("#evidence-terms", Input).value
            )
        except Failure as exc:
            self.status(str(exc))
            return
        self.run(terms)

    def run(self, terms):
        self.cancel.set()  # A newer question replaces one still being prepared.
        self.cancel = threading.Event()
        self.find(terms, self.cancel)

    @work(exclusive=True, group="evidence")
    async def find(self, terms, cancel):
        def report(done, total):
            if not cancel.is_set():
                self.step = done, total

        def look():
            index = self.app.search_index(self.workspace)
            return evidence.gather(index, terms, progress=report, cancel=cancel)

        self.step = None
        self.ticker.resume()
        try:
            found = await asyncio.to_thread(look)
        except search.Cancelled:
            return
        except Failure as exc:
            self.show(None)
            self.status(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.show(None)
            self.status("Could not read this workspace. No files were changed.")
            return
        finally:
            if cancel is self.cancel:
                self.ticker.pause()
        self.show(found)

    def show(self, found):
        self.found = found
        self.excluded = set()
        self.render_passages()
        if found is not None:
            self.status(evidence.summary(found))
            if found.passages:
                self.query_one("#evidence-passages").focus()

    def render_passages(self, highlighted=0):
        listing = self.query_one("#evidence-passages", OptionList)
        listing.clear_options()
        passages = self.found.passages if self.found else ()
        listing.add_options(
            Option(passage_text(n, p, n not in self.excluded), id=f"passage-{n}")
            for n, p in enumerate(passages, 1)
        )
        if passages:
            listing.highlighted = min(highlighted, len(passages) - 1)
        self.update_buttons()

    def selection(self):
        listing = self.query_one("#evidence-passages", OptionList)
        if self.found is None or listing.highlighted is None:
            return None, None
        number = listing.highlighted + 1
        return number, self.found.passages[number - 1]

    @on(OptionList.OptionHighlighted)
    def update_buttons(self):
        _, passage = self.selection()
        for name in ("open", "toggle"):
            self.query_one(f"#evidence-{name}", Button).disabled = passage is None

    @property
    def included(self):
        """The passages kept for use, in order."""
        if self.found is None:
            return ()
        return tuple(
            p for n, p in enumerate(self.found.passages, 1) if n not in self.excluded
        )

    @on(Button.Pressed, "#evidence-toggle")
    def action_toggle(self):
        number, passage = self.selection()
        if passage is None:
            return
        self.excluded ^= {number}
        self.render_passages(number - 1)
        kept = len(self.included)
        self.status(
            f"{evidence.summary(self.found)}\n{kept} of {len(self.found.passages)} passages included."
        )

    @on(OptionList.OptionSelected)
    @on(Button.Pressed, "#evidence-open")
    def open_passage(self):
        _, passage = self.selection()
        if passage is None:
            return
        if passage.from_note:
            reader = NoteReader(self.workspace, passage.note, passage.ref.section)
        else:
            reader = TranscriptReader(
                self.workspace, passage.source_id, passage.ref.first
            )
        self.app.push_screen(reader)

    def action_question(self):
        self.query_one("#evidence-question").focus()

    @on(Button.Pressed, "#evidence-back")
    def action_back(self):
        self.dismiss()
