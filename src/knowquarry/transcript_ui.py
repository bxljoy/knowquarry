"""Read and verify a local transcript without invoking acquisition or analysis."""

import asyncio
import re
from bisect import bisect_right
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.events import Resize
from textual.geometry import Offset
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Static, TextArea
from textual.widgets.text_area import Selection

from . import services, transcript_view
from .archive import Failure
from .notes_ui import OpenNoteScreen


class OpenTranscriptScreen(OpenNoteScreen):
    document_name = "transcript"
    disclosure = "Open the archived Markdown, not the in-app reading view. Leave the file unchanged to preserve its checksum."
    open_document = staticmethod(services.open_transcript)
    reveal_document = staticmethod(services.reveal_transcript)
    document_path = staticmethod(services.transcript_path)


class TranscriptReader(Screen):
    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("t", "toggle_mode", "Switch view", show=False),
        Binding("ctrl+f", "find", "Find", priority=True),
        Binding("slash", "find", "Find", show=False),
        Binding("f3", "next_match", "Next match"),
        Binding("shift+f3", "prev_match", "Previous match"),
    ]
    DEFAULT_CSS = """
    TranscriptReader #transcript-title { height: auto; max-height: 3; text-style: bold; text-overflow: ellipsis; padding: 0 1; }
    TranscriptReader #transcript-details { height: auto; max-height: 3; color: $text-muted; text-overflow: ellipsis; padding: 0 1; }
    TranscriptReader #reading-transcript { height: 1fr; min-height: 1; border: none; padding: 0 1; }
    TranscriptReader #transcript-search { height: 3; }
    TranscriptReader #transcript-match { height: 1; padding: 0 1; text-overflow: ellipsis; }
    TranscriptReader #transcript-actions { height: auto; padding: 0 1; }
    TranscriptReader Button { min-width: 0; width: auto; height: 1; padding: 0 1; border: none; }
    """

    def __init__(self, workspace, source_id, segment=None):
        """Open at the top, or in Timed segments at one archived segment ID."""
        super().__init__()
        self.workspace, self.source_id = workspace, source_id
        self.segment = segment
        self.document = None
        self.timed = segment is not None
        self.blocks = ()
        self.segment_starts = ()
        self.search_term = ""
        self.matches = []
        self.match_index = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Archived transcript", id="transcript-title", markup=False)
        yield Static("Reading transcript…", id="transcript-details", markup=False)
        yield TextArea(
            id="reading-transcript",
            read_only=True,
            show_cursor=False,
            compact=True,
            highlight_cursor_line=False,
            soft_wrap=True,
        )
        yield Input(placeholder="Find text (Enter to search)", id="transcript-search")
        yield Static("", id="transcript-match", markup=False)
        with Horizontal(id="transcript-actions"):
            yield Button("Back", id="transcript-back")
            yield Button("Timed segments", id="transcript-mode", disabled=True)
            yield Button("Find", id="transcript-find", disabled=True)
            yield Button("Open externally", id="transcript-external", disabled=True)
            yield Button("Original video", id="transcript-video", disabled=True)
        yield Footer()

    @property
    def viewport(self):
        return self.query_one("#reading-transcript", TextArea)

    def on_mount(self):
        self.query_one("#transcript-search").display = False
        self.query_one("#transcript-match").display = False
        self.viewport.focus()
        self.load_transcript()

    def on_resize(self, event: Resize):
        compact = event.size.width < 72
        self.query_one("#transcript-external", Button).label = (
            "Open file" if compact else "Open externally"
        )
        self.query_one("#transcript-video", Button).label = (
            "Video" if compact else "Original video"
        )

    @work
    async def load_transcript(self):
        details = self.query_one("#transcript-details", Static)
        try:
            self.document = await asyncio.to_thread(
                transcript_view.read, self.workspace, self.source_id
            )
        except (Failure, OSError, ValueError, AttributeError, KeyError, TypeError):
            details.update(
                "Could not read the archived transcript. No files were changed."
            )
            return
        self.query_one("#transcript-title", Static).update(Text(self.document.title))
        details.update(Text(self.document.details))
        for action in ("mode", "find", "external"):
            self.query_one(f"#transcript-{action}", Button).disabled = False
        self.query_one("#transcript-video", Button).disabled = self.document.url is None
        self.show_mode(0)
        if self.segment is not None:
            self._show_segment()

    def _show_segment(self):
        for row, segment in enumerate(self.document.segments):
            if segment.id == self.segment:
                start = len(self.blocks[row].prefix)
                end = start + len(segment.text)
                self.viewport.selection = Selection((row, start), (row, end))
                self._scroll_to(row, 0)
                return
        self.notify("That passage was not found in the archived transcript.")

    def _anchor(self):
        row, column = self.viewport.wrapped_document.offset_to_location(
            Offset(0, self.viewport.scroll_offset.y)
        )
        index = row if self.timed else (row + 1) // 2
        block = self.blocks[min(index, len(self.blocks) - 1)]
        offset = bisect_right(block.offsets, max(0, column - len(block.prefix))) - 1
        return block.start + max(0, offset)

    def _scroll_to(self, row, column):
        offset = self.viewport.wrapped_document.location_to_offset((row, column))
        self.viewport.scroll_to(y=offset.y, animate=False, immediate=True)

    def show_mode(self, anchor):
        self.blocks = self.document.blocks(self.timed)
        self.segment_starts = tuple(block.start for block in self.blocks)
        spacing = "\n" if self.timed else "\n\n"
        self.viewport.load_text(
            spacing.join(block.prefix + block.text for block in self.blocks)
        )
        # load_text() repaints only when the wrapped height changes.
        self.viewport.refresh()
        index = bisect_right(self.segment_starts, anchor) - 1
        block = self.blocks[index]
        row = index if self.timed else index * 2
        column = len(block.prefix) + block.offsets[anchor - block.start]
        self._scroll_to(row, column)
        self.query_one("#transcript-mode", Button).label = (
            "Reading view" if self.timed else "Timed segments"
        )
        self._update_matches()

    @on(Button.Pressed, "#transcript-mode")
    def action_toggle_mode(self):
        if self.document:
            anchor = self._anchor()
            self.timed = not self.timed
            self.show_mode(anchor)
            self.viewport.focus()

    @on(Button.Pressed, "#transcript-find")
    def action_find(self):
        if self.document:
            field = self.query_one("#transcript-search", Input)
            field.display = True
            field.focus()

    @on(Input.Submitted, "#transcript-search")
    def search(self, event):
        self.search_term = " ".join(event.value.split())
        event.input.display = False
        self.viewport.selection = Selection.cursor((0, 0))
        self.viewport.focus()
        self._update_matches()
        if self.matches:
            self.action_next_match()

    def _update_matches(self):
        self.matches = []
        self.match_index = None
        if self.search_term:
            pattern = re.compile(re.escape(self.search_term), re.IGNORECASE)
            for i, block in enumerate(self.blocks):
                row = i if self.timed else i * 2
                width = len(block.prefix)
                self.matches.extend(
                    (row, width + m.start(), width + m.end())
                    for m in pattern.finditer(block.text)
                )
        self._match_status()

    def _match_status(self):
        status = self.query_one("#transcript-match", Static)
        status.display = bool(self.search_term)
        if not self.matches:
            summary = "No matches"
        elif self.match_index is None:
            summary = f"{len(self.matches):,} matches"
        else:
            summary = f"Match {self.match_index + 1:,} of {len(self.matches):,}"
        status.update(Text(f"{summary} · {self.search_term}"))

    def _jump_match(self, step):
        if not self.matches:
            return
        current = (
            self.match_index if self.match_index is not None else -1 if step > 0 else 0
        )
        self.match_index = (current + step) % len(self.matches)
        row, start, end = self.matches[self.match_index]
        self.viewport.selection = Selection((row, start), (row, end))
        self._scroll_to(row, start)
        self._match_status()

    def action_next_match(self):
        self._jump_match(1)

    def action_prev_match(self):
        self._jump_match(-1)

    @on(Button.Pressed, "#transcript-external")
    def action_external(self):
        if self.document:
            self.app.push_screen(
                OpenTranscriptScreen(self.workspace, self.source_id),
                lambda message: self.notify(message) if message else None,
            )

    @on(Button.Pressed, "#transcript-video")
    def action_original(self):
        if self.document and self.document.url:
            self.app.open_url(self.document.url)

    @on(Button.Pressed, "#transcript-back")
    def action_back(self):
        self.dismiss()
