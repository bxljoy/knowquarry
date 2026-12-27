"""Choose an external reader for an archived note without changing system settings."""

import asyncio
from typing import ClassVar
from urllib.parse import unquote

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Checkbox,
    Footer,
    Header,
    Label,
    Markdown,
    Select,
    Static,
)

from . import config, note_access, services
from .archive import Failure, bounded
from .note_render import HEADINGS, clean


class OpenNoteScreen(ModalScreen[str | None]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    OpenNoteScreen { align: center middle; }
    OpenNoteScreen > Vertical { width: 94%; max-width: 76; height: 90%; border: round $accent; padding: 0 1; background: $surface; }
    OpenNoteScreen VerticalScroll { height: 1fr; }
    OpenNoteScreen Horizontal { height: auto; }
    OpenNoteScreen Button { width: 1fr; min-width: 0; margin-right: 1; }
    """

    document_name = "learning note"
    disclosure = "Open the archived Markdown file, which may use the older citation-heavy format. To read the clean version, return to the reader."

    def open_document(self, *args):
        return services.open_note(*args)

    def reveal_document(self, *args):
        return services.reveal_note(*args)

    def document_path(self, *args):
        return services.note_path(*args)

    def __init__(self, workspace, path):
        super().__init__()
        self.workspace = workspace
        self.path = path

    def compose(self) -> ComposeResult:
        choices = services.note_editors()
        preferred = self.app.config.note_editor
        available = preferred in {editor for _, editor in choices}
        with Vertical():
            yield Label(f"Open {self.document_name} with…", classes="title")
            with VerticalScroll():
                yield Static(self.disclosure)
                yield Select(
                    choices,
                    value=preferred if available else "system",
                    allow_blank=False,
                    id="note-editor",
                )
                yield Checkbox("Remember this choice in KnowQuarry", id="note-remember")
                yield Static(
                    "" if available else "Your preferred editor isn't available.",
                    id="note-result",
                    markup=False,
                )
            with Horizontal():
                yield Button("Show in folder", id="note-reveal")
                yield Button("Copy path", id="note-copy")
            with Horizontal():
                yield Button("Cancel", id="note-cancel")
                yield Button(
                    "Open file" if self.document_name == "transcript" else "Open note",
                    id="note-confirm",
                    variant="primary",
                )

    def on_mount(self):
        self.query_one("#note-cancel", Button).focus()

    @on(Button.Pressed, "#note-cancel")
    def action_cancel(self):
        self.dismiss(None)

    def show(self, text):
        widget = self.query_one("#note-result", Static)
        widget.update(text)
        widget.scroll_visible()

    @on(Button.Pressed, "#note-confirm")
    def open(self):
        editor = self.query_one("#note-editor", Select).value
        try:
            if editor == "system":
                self.open_document(self.workspace, self.path)
            else:
                self.open_document(self.workspace, self.path, editor)
        except Failure as exc:
            self.show(str(exc))
        except OSError:
            self.show(
                "Could not start the editor. Choose another option or copy the path."
            )
        else:
            if self.query_one("#note-remember", Checkbox).value:
                try:
                    saved = config.load(self.app.config_path)
                    if saved is None:
                        raise config.ConfigError("No preferences to update")
                    config.save(
                        saved.with_(note_editor=editor),
                        self.app.config_path,
                        replace_existing=True,
                    )
                    self.app.config = self.app.config.with_(note_editor=editor)
                except (OSError, Failure):
                    self.dismiss(
                        "Asked the editor to open the note, but could not save your preference."
                    )
                    return
            self.dismiss(f"Asked the editor to open the {self.document_name}.")

    @on(Button.Pressed, "#note-reveal")
    def reveal(self):
        try:
            self.reveal_document(self.workspace, self.path)
        except Failure as exc:
            self.show(str(exc))
        except OSError:
            self.show("Could not open the file browser. Use Copy path instead.")
        else:
            self.dismiss(f"Asked the file browser to show the {self.document_name}.")

    @on(Button.Pressed, "#note-copy")
    def copy(self):
        try:
            path = self.document_path(self.workspace, self.path)
        except (Failure, OSError):
            self.show(f"The archived {self.document_name} is unavailable.")
        else:
            self.app.copy_to_clipboard(str(path))
            self.show(f"Note path sent to the terminal clipboard:\n{path}")


class NoteReader(Screen):
    """Render a saved note from its structured result without opening an editor."""

    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    NoteReader VerticalScroll { height: 1fr; padding: 0 2; }
    NoteReader Horizontal, EvidenceScreen Horizontal { height: auto; }
    NoteReader Button, EvidenceScreen Button { width: auto; min-width: 0; margin-right: 1; }
    EvidenceScreen VerticalScroll { height: 1fr; padding: 0 2; }
    """

    def __init__(self, workspace, path, section=None, ordinal=None):
        """Open at the top, at one section of the note, or at one of its statements:
        the `ordinal`-th (from 0) of that section."""
        super().__init__()
        self.workspace = workspace
        self.path = path
        self.section = section
        self.ordinal = ordinal
        self.document = None
        self.shown = None  # The block scrolled to.

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Static("Opening saved note…", id="reader-status", markup=False)
            yield Markdown(id="reading-note", open_links=False)
        with Horizontal():
            yield Button("Back", id="reader-back")
            yield Button("Open externally", id="reader-external")
            yield Button("Original source", id="reader-source", disabled=True)
        yield Footer()

    def on_mount(self):
        self.load_note()

    @work
    async def load_note(self):
        status = self.query_one("#reader-status", Static)
        try:
            self.document = await asyncio.to_thread(
                note_access.reading, self.workspace, self.path
            )
        except (Failure, OSError, ValueError, KeyError, TypeError, AttributeError):
            status.update("Could not read the saved analysis. No analysis was run.")
            return
        await self.query_one(Markdown).update(self.document.markdown)
        status.display = False
        self.query_one("#reader-source", Button).disabled = False
        self.query_one(VerticalScroll).focus()
        if self.section is not None:
            self.call_after_refresh(self.show_section)

    def show_section(self):
        heading = HEADINGS.get(self.section)
        toc = self.query_one(Markdown).table_of_contents
        toc_ids = {b for _, _, b in toc}
        for _, title, block in toc:
            if title == heading:
                target = self.query_one(f"#{block}")
                if self.ordinal is not None:
                    blocks = list(target.parent.children)
                    after = blocks[blocks.index(target) + 1 :]
                    statements = []
                    for found in after:
                        if found.id in toc_ids:
                            break  # The next section.
                        statements.append(found)
                    if self.ordinal < len(statements):
                        target = statements[self.ordinal]
                self.shown = target
                target.scroll_visible(top=True, animate=False)
                return

    @on(Button.Pressed, "#reader-back")
    def action_back(self):
        self.dismiss()

    @on(Button.Pressed, "#reader-external")
    def external(self):
        self.app.push_screen(
            OpenNoteScreen(self.workspace, self.path), self.external_finished
        )

    def external_finished(self, message):
        if message:
            self.notify(message)

    @on(Button.Pressed, "#reader-source")
    def open_source(self):
        if self.document is None:
            return
        if self.document.url:
            self.app.open_url(self.document.url)
        else:
            self.app.push_screen(OriginalTranscript(self.document.original))

    @on(Markdown.LinkClicked)
    def follow_link(self, event):
        # Only the single verified attribution URL is actionable; never open model text URLs.
        if (
            self.document
            and self.document.url
            and event.href == unquote(self.document.url)
        ):
            self.app.open_url(self.document.url)


class EvidenceScreen(Screen):
    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]

    def __init__(self, workspace, path):
        super().__init__()
        self.workspace, self.path = workspace, path

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Label("Evidence & analysis details", classes="title")
            yield Static("Reading saved evidence…", id="evidence-body", markup=False)
        with Horizontal():
            yield Button("Back", id="evidence-back")
        yield Footer()

    def on_mount(self):
        self.load_evidence()

    @work
    async def load_evidence(self):
        try:
            text = await asyncio.to_thread(
                note_access.evidence, self.workspace, self.path
            )
        except (Failure, OSError, ValueError, KeyError, TypeError, AttributeError):
            text = "Could not read the saved evidence. No analysis was run."
        self.query_one("#evidence-body", Static).update(text)
        self.query_one(VerticalScroll).focus()

    @on(Button.Pressed, "#evidence-back")
    def action_back(self):
        self.dismiss()


class OriginalTranscript(EvidenceScreen):
    def __init__(self, path):
        super().__init__(path.parent, path)

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Label("Original transcript", classes="title")
            yield Static(
                "Reading original transcript…", id="evidence-body", markup=False
            )
        with Horizontal():
            yield Button("Back", id="evidence-back")
        yield Footer()

    @work
    async def load_evidence(self):
        try:
            body = await asyncio.to_thread(bounded, self.path)
            text = body.decode("utf-8-sig", errors="replace")
            # A lone CR is a line break in old files, as when they are archived.
            text = clean(text.replace("\r\n", "\n").replace("\r", "\n"))
        except (Failure, OSError):
            text = "Could not read the original transcript."
        self.query_one("#evidence-body", Static).update(text)
        self.query_one(VerticalScroll).focus()
