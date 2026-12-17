"""Selection and confirmation for recoverable Library removal."""

from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, SelectionList, Static


class ConfirmRemoval(ModalScreen[bool]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Keep items")]
    DEFAULT_CSS = """
    ConfirmRemoval { align: center middle; }
    ConfirmRemoval > Vertical { width: 92%; max-width: 76; height: auto; max-height: 92%; padding: 1 2; border: round $warning; background: $surface; }
    ConfirmRemoval VerticalScroll { height: auto; max-height: 12; }
    ConfirmRemoval Horizontal { height: auto; }
    ConfirmRemoval Button { width: 1fr; min-width: 0; }
    """

    def __init__(self, titles, *, note=False):
        super().__init__()
        self.titles, self.note = titles, note

    def compose(self) -> ComposeResult:
        kind = (
            "the selected learning note and its evidence"
            if self.note
            else f"{len(self.titles)} transcript(s) and their analyses"
        )
        with Vertical():
            yield Label("Move to Library Trash?", classes="title")
            yield Static(
                f"Move {kind} to .trash in this workspace. "
                + (
                    "The transcript stays in the Library."
                    if self.note
                    else "Unrelated archives stay in the Library."
                )
            )
            with VerticalScroll():
                yield Static("\n".join(self.titles), markup=False)
            with Horizontal():
                yield Button("Keep items", id="library-keep")
                yield Button(
                    "Move to Trash", id="library-confirm-removal", variant="warning"
                )

    def on_mount(self):
        self.query_one("#library-keep").focus()

    @on(Button.Pressed, "#library-keep")
    def action_cancel(self):
        self.dismiss(False)

    @on(Button.Pressed, "#library-confirm-removal")
    def confirm(self):
        self.dismiss(True)


class ChooseTranscripts(ModalScreen[tuple[str, ...]]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ChooseTranscripts { align: center middle; }
    ChooseTranscripts > Vertical { width: 92%; max-width: 88; height: 85%; border: round $accent; padding: 0 2; background: $surface; }
    ChooseTranscripts SelectionList { height: 1fr; }
    ChooseTranscripts Horizontal { height: auto; }
    ChooseTranscripts Button { width: 1fr; min-width: 0; }
    """

    def __init__(self, sources):
        super().__init__()
        self.sources = sources

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Select transcripts to delete", classes="title")
            yield Static(
                "Click or press Space on rows. Review your selection before moving anything."
            )
            yield SelectionList(
                *[
                    (Text(f"{source.title} · {source.language}"), source.source_id)
                    for source in self.sources
                ],
                id="library-multi-select",
            )
            with Horizontal():
                yield Button("Cancel", id="library-multi-cancel")
                yield Button(
                    "Review deletion",
                    id="library-multi-review",
                    disabled=True,
                    variant="primary",
                )

    @on(SelectionList.SelectedChanged)
    def update_selection(self):
        self.query_one("#library-multi-review", Button).disabled = not self.query_one(
            SelectionList
        ).selected

    @on(Button.Pressed, "#library-multi-cancel")
    def action_cancel(self):
        self.dismiss(())

    @on(Button.Pressed, "#library-multi-review")
    def review(self):
        self.dismiss(tuple(self.query_one(SelectionList).selected))
