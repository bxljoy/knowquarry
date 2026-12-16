"""Browse one local workspace and run single-source offline previews."""

from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
)

from . import services
from .archive import Failure


class ImportScreen(ModalScreen[str | None]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ImportScreen { align: center middle; }
    ImportScreen > Vertical { width: 90%; height: 90%; border: round $accent; padding: 0 1; background: $surface; }
    ImportScreen DirectoryTree { height: 8; }
    ImportScreen VerticalScroll { height: 1fr; }
    ImportScreen Input { height: 3; }
    ImportScreen #import-error { color: $error; }
    """

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Import an authorized local transcript", classes="title")
            with VerticalScroll():
                yield DirectoryTree(Path.home(), id="file-picker")
                yield Label(
                    "Pick a file above or enter its absolute path (.txt, .md, .vtt, .srt, .json)."
                )
                yield Input(placeholder="Transcript path", id="import-path")
                yield Input(
                    placeholder="Title (optional; defaults to filename)",
                    id="import-title",
                )
                yield Input(
                    placeholder="Language tag (optional, e.g. en)", id="import-language"
                )
                yield Input(
                    placeholder="Origin (optional, never fetched)", id="import-origin"
                )
                yield Select(
                    [
                        ("Caption type: Unknown", "unknown"),
                        ("Manual", "manual"),
                        ("Automatic", "auto"),
                    ],
                    value="unknown",
                    allow_blank=False,
                    id="import-caption",
                )
            yield Static("", id="import-error", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="import-cancel")
                yield Button("Import", id="import-confirm", variant="primary")

    @on(DirectoryTree.FileSelected, "#file-picker")
    def pick_file(self, event):
        self.query_one("#import-path", Input).value = str(event.path)

    @on(Button.Pressed, "#import-cancel")
    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#import-confirm")
    def import_file(self):
        def field(name):
            return self.query_one(f"#import-{name}", Input).value

        try:
            path = Path(field("path")).expanduser()
            if not path.is_absolute():
                raise Failure("Choose a transcript or enter an absolute path.")
            source_id = services.import_file(
                self.workspace,
                services.ImportRequest(
                    path,
                    title=field("title").strip() or None,
                    origin=field("origin").strip() or None,
                    language=field("language").strip() or None,
                    caption_type=self.query_one("#import-caption", Select).value,
                ),
            )
        except Failure as exc:
            self.query_one("#import-error", Static).update(str(exc))
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            self.query_one("#import-error", Static).update(
                "Invalid transcript or inaccessible file."
            )
        else:
            self.dismiss(source_id)


class LibraryScreen(Screen):
    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    LibraryScreen > Vertical { padding: 0 2; }
    LibraryScreen DataTable { height: 1fr; }
    LibraryScreen #library-status { height: auto; margin: 1 0; }
    """

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.sources = []
        self.previews = {}
        self.busy = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            yield Label("Transcript Library", classes="title")
            yield Static(
                "Select one transcript. Previews are offline extracts, not AI study guides."
            )
            yield DataTable(id="sources", cursor_type="row")
            yield Static("", id="library-status", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Back", id="library-back")
                yield Button("Import", id="library-import")
                yield Button(
                    "Run offline preview", id="library-preview", variant="primary"
                )
                yield Button("Open note", id="library-open")
        yield Footer()

    def on_mount(self):
        self.query_one("#sources", DataTable).add_columns(
            "Title", "Language", "Captions", "Note"
        )
        self.refresh_sources()

    def status(self, text):
        self.query_one("#library-status", Static).update(text)

    def refresh_sources(self, select=None):
        table = self.query_one("#sources", DataTable)
        table.clear()
        try:
            self.sources = services.list_sources(self.config.workspace)
        except Failure as exc:
            self.sources = []
            self.status(str(exc))
        except (OSError, RuntimeError):
            self.sources = []
            self.status("Could not read the workspace library.")
        else:
            self.status(
                ""
                if self.sources
                else "No transcripts yet. Import a local file to get started."
            )
        for index, source in enumerate(self.sources):
            if source.source_id in self.previews:
                _, coverage = self.previews[source.source_id]
                note = f"{coverage} · mock"
            elif source.note:
                note = f"{source.note.coverage} · {source.note.runtime}"
            else:
                note = "—"
            table.add_row(
                Text(source.title),
                Text(source.language),
                source.caption_type,
                Text(note),
                key=source.source_id,
            )
            if source.source_id == select:
                table.move_cursor(row=index)
        self.update_buttons()

    def selection(self):
        row = self.query_one("#sources", DataTable).cursor_row
        return self.sources[row] if 0 <= row < len(self.sources) else None

    def note_for(self, source):
        if source.source_id in self.previews:
            return self.previews[source.source_id][0]
        return source.note.path if source.note else None

    @on(DataTable.RowHighlighted, "#sources")
    def update_buttons(self):
        source = self.selection()
        for action in ("back", "import"):
            self.query_one(f"#library-{action}", Button).disabled = self.busy
        self.query_one("#library-preview", Button).disabled = (
            self.busy or source is None
        )
        self.query_one("#library-open", Button).disabled = (
            self.busy or source is None or self.note_for(source) is None
        )

    @on(Button.Pressed, "#library-back")
    def action_back(self):
        if not self.busy:
            self.dismiss()

    @on(Button.Pressed, "#library-import")
    def choose_import(self):
        if not self.busy:
            self.app.push_screen(ImportScreen(self.config.workspace), self.after_import)

    def after_import(self, source_id):
        if source_id is not None:
            self.refresh_sources(source_id)
            self.status("Transcript ready in the Library.")

    @on(Button.Pressed, "#library-preview")
    def start_preview(self):
        source = self.selection()
        if source is not None and not self.busy:
            self.busy = True
            self.update_buttons()
            self.status(f"Running offline preview for {source.title}…")
            self.run_preview(source.source_id)

    @work(thread=True)
    def run_preview(self, source_id):
        request = services.PreviewRequest(
            source_id, self.config.profile, self.config.timeout_seconds
        )
        try:
            outcome = services.preview_source(self.config.workspace, request)
        except Failure as exc:
            self.app.call_from_thread(self.preview_finished, source_id, None, str(exc))
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            self.app.call_from_thread(
                self.preview_finished,
                source_id,
                None,
                "Invalid data or inaccessible workspace.",
            )
        else:
            self.app.call_from_thread(
                self.preview_finished,
                source_id,
                outcome,
                "Offline preview ready. Choose Open note to read it.",
            )

    def preview_finished(self, source_id, outcome, message):
        self.busy = False
        if outcome is not None:
            self.previews[source_id] = outcome
        self.refresh_sources(source_id)
        self.status(message)

    @on(Button.Pressed, "#library-open")
    def open_note(self):
        source = self.selection()
        path = self.note_for(source) if source else None
        if self.busy or path is None:
            return
        try:
            services.open_note(self.config.workspace, path)
        except Failure as exc:
            self.status(f"{exc}\n{path}")
        except (OSError, RuntimeError):
            self.status(f"Could not launch the system file opener.\n{path}")
        else:
            self.status(f"Requested the system file opener for:\n{path}")
