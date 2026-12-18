"""Language selection and confirmation for recoverable Library removal."""

from collections import Counter
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, OptionList, Select, Static
from textual.widgets.option_list import Option

from .languages import language_key, language_name

ALL = ""


def language_counts(sources):
    return Counter(language_key(source.language) for source in sources)


def language_options(sources):
    counts = language_counts(sources)
    return [(f"All languages ({len(sources)})", ALL)] + [
        (f"{language_name(tag)} ({counts[tag]})", tag)
        for tag in sorted(
            counts, key=lambda tag: (tag == "und", language_name(tag).casefold(), tag)
        )
    ]


def filtered_sources(sources, value):
    return [
        source
        for source in sources
        if value == ALL or language_key(source.language) == value
    ]


def language_cell(language):
    tag = language_key(language)
    return tag if tag != "und" else "Unknown"


def language_width(sources):
    # Keep common tags and Unknown intact; uncommon long tags remain available in the filter.
    return min(
        20,
        max(
            8,
            max((len(language_cell(source.language)) for source in sources), default=0),
        ),
    )


def title_text(title):
    return " ".join("".join(c if c.isprintable() else " " for c in title).split())


class ConfirmRemoval(ModalScreen[bool]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Keep items")]
    DEFAULT_CSS = """
    ConfirmRemoval { align: center middle; }
    ConfirmRemoval > Vertical { width: 96%; max-width: 80; height: 90%; max-height: 28; padding: 0 1; border: round $warning; background: $surface; }
    ConfirmRemoval VerticalScroll { height: 1fr; }
    ConfirmRemoval Horizontal { height: auto; }
    ConfirmRemoval Button { width: 1fr; min-width: 0; }
    ConfirmRemoval #removal-title { text-style: bold; height: 1; }
    """

    def __init__(self, selection, *, note=False):
        super().__init__()
        self.selection, self.note = selection, note

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Move to Library Trash?", id="removal-title")
            if self.note:
                yield Static(
                    "Remove one saved note and its evidence. The transcript stays in the Library."
                )
                content = "\n".join(self.selection)
            else:
                bundles = sum(len(item.analyses) for item in self.selection)
                yield Static(
                    f"Transcripts: {len(self.selection)} · Saved analysis bundles: {bundles}",
                    id="removal-counts",
                )
                yield Static(
                    "Unselected transcripts and unrelated analyses stay in the Library."
                )
                labels = ", ".join(
                    label
                    for label, key in language_options(self.selection)
                    if key != ALL
                )
                content = (
                    "Languages: "
                    + labels
                    + "\n\nSelected transcripts:\n"
                    + "\n".join(
                        f"{language_cell(item.language)} · {title_text(item.title)}"
                        for item in self.selection
                    )
                )
            with VerticalScroll(id="removal-items"):
                yield Static(content, id="removal-detail", markup=False)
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


class CheckList(OptionList):
    # Use OptionList's built-in pointer and keyboard handling with explicit checkbox text.
    BINDINGS: ClassVar = [Binding("space", "select", "Toggle selection", show=False)]


class ChooseTranscripts(ModalScreen[tuple[str, ...]]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ChooseTranscripts { align: center middle; }
    ChooseTranscripts > Vertical { width: 96%; max-width: 92; height: 95%; border: round $accent; padding: 0 1; background: $surface; }
    ChooseTranscripts #library-multi-select { height: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }
    ChooseTranscripts Horizontal { height: auto; }
    ChooseTranscripts Button { width: 1fr; min-width: 0; }
    ChooseTranscripts #batch-title { text-style: bold; height: 1; }
    ChooseTranscripts #batch-count { height: 1; }
    ChooseTranscripts #batch-columns { height: 1; text-style: bold; }
    """

    def __init__(self, sources):
        super().__init__()
        self.sources = sources
        self.lang_width = language_width(sources)
        self.selected = set()
        self.visible_sources = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Select transcripts to delete", id="batch-title")
            yield Select(
                language_options(self.sources),
                value=ALL,
                allow_blank=False,
                id="batch-language",
                tooltip="Subtitle language filter",
            )
            with Horizontal():
                yield Button("Select all visible", id="library-select-visible")
                yield Button("Clear selection", id="library-clear-selection")
            yield Static("", id="batch-count", markup=False)
            yield Static(
                "    " + "Lang".ljust(self.lang_width) + "  Title",
                id="batch-columns",
                markup=False,
            )
            yield CheckList(id="library-multi-select", markup=False, compact=True)
            with Horizontal():
                yield Button("Cancel", id="library-multi-cancel")
                yield Button(
                    "Review deletion",
                    id="library-multi-review",
                    disabled=True,
                    variant="primary",
                )

    def on_mount(self):
        self.filter_list()
        self.query_one(CheckList).focus()

    def _prompt(self, source):
        marker = "[✓]" if source.source_id in self.selected else "[ ]"
        tag = Text(language_cell(source.language))
        tag.truncate(self.lang_width, overflow="ellipsis", pad=True)
        return Text(marker + " ") + tag + Text("  " + title_text(source.title))

    @on(Select.Changed, "#batch-language")
    def filter_list(self):
        value = self.query_one(Select).value
        self.visible_sources = filtered_sources(self.sources, value)
        options = self.query_one(CheckList)
        options.clear_options().add_options(
            Option(self._prompt(source), id=source.source_id)
            for source in self.visible_sources
        )
        if self.visible_sources:
            options.highlighted = 0
        self.update_selection()

    def update_selection(self):
        hidden = len(
            self.selected - {source.source_id for source in self.visible_sources}
        )
        count = len(self.selected)
        label = f"{count} selected" + (
            f" · {hidden} hidden by current filter" if hidden else ""
        )
        self.query_one("#batch-count", Static).update(label)
        review = self.query_one("#library-multi-review", Button)
        review.label = f"Review deletion ({count})" if count else "Review deletion"
        review.disabled = not count
        self.query_one("#library-clear-selection", Button).disabled = not count

    def redraw_selection(self):
        options = self.query_one(CheckList)
        for source in self.visible_sources:
            options.replace_option_prompt(source.source_id, self._prompt(source))
        self.update_selection()

    @on(OptionList.OptionSelected, "#library-multi-select")
    def toggle_source(self, event):
        self.selected.symmetric_difference_update((event.option_id,))
        self.redraw_selection()

    @on(Button.Pressed, "#library-select-visible")
    def select_visible(self):
        self.selected.update(source.source_id for source in self.visible_sources)
        self.redraw_selection()

    @on(Button.Pressed, "#library-clear-selection")
    def clear_choices(self):
        self.selected.clear()
        self.redraw_selection()

    @on(Button.Pressed, "#library-multi-cancel")
    def action_cancel(self):
        self.dismiss(())

    @on(Button.Pressed, "#library-multi-review")
    def review(self):
        self.dismiss(
            tuple(
                source.source_id
                for source in self.sources
                if source.source_id in self.selected
            )
        )
