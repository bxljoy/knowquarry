"""Choose an external reader for an archived note without changing system settings."""

from typing import ClassVar

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Label, Select, Static

from . import config, services
from .archive import Failure


class OpenNoteScreen(ModalScreen[str | None]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    OpenNoteScreen { align: center middle; }
    OpenNoteScreen > Vertical { width: 94%; max-width: 76; height: 90%; border: round $accent; padding: 0 1; background: $surface; }
    OpenNoteScreen VerticalScroll { height: 1fr; }
    OpenNoteScreen Horizontal { height: auto; }
    OpenNoteScreen Button { width: 1fr; min-width: 0; margin-right: 1; }
    """

    def __init__(self, workspace, path):
        super().__init__()
        self.workspace = workspace
        self.path = path

    def compose(self) -> ComposeResult:
        choices = services.note_editors()
        preferred = self.app.config.note_editor
        available = preferred in {editor for _, editor in choices}
        with Vertical():
            yield Label("Open learning note with…", classes="title")
            with VerticalScroll():
                yield Static(
                    "Choose an installed editor to avoid the system Markdown file association."
                )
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
                yield Button("Open note", id="note-confirm", variant="primary")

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
                services.open_note(self.workspace, self.path)
            else:
                services.open_note(self.workspace, self.path, editor)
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
            self.dismiss("Asked the editor to open the learning note.")

    @on(Button.Pressed, "#note-reveal")
    def reveal(self):
        try:
            services.reveal_note(self.workspace, self.path)
        except Failure as exc:
            self.show(str(exc))
        except OSError:
            self.show("Could not open the file browser. Use Copy path instead.")
        else:
            self.dismiss("Asked the file browser to show the learning note.")

    @on(Button.Pressed, "#note-copy")
    def copy(self):
        try:
            path = services.note_path(self.workspace, self.path)
        except (Failure, OSError):
            self.show("The archived note is unavailable.")
        else:
            self.app.copy_to_clipboard(str(path))
            self.show(f"Note path sent to the terminal clipboard:\n{path}")
