"""Dialogs for personal tags. They only choose; the Library saves the result."""

import re
from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from .archive import Failure
from .library_manage_ui import CheckList
from .tags import clean, fold, order

ALL, SOME, NONE = "[✓]", "[~]", "[ ]"
CSS = """
    {0} {{ align: center middle; }}
    {0} > Vertical {{ width: 96%; max-width: 64; height: 95%; max-height: 26; border: round $accent; padding: 0 1; background: $surface; }}
    {0} OptionList {{ height: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }}
    {0} Horizontal {{ height: auto; }}
    {0} Button {{ width: 1fr; min-width: 0; }}
    {0} #tag-title {{ text-style: bold; height: 1; }}
    {0} #tag-hint {{ height: auto; color: $text-muted; }}
    {0} #tag-problem {{ height: auto; color: $error; }}
"""


def transcripts(count):
    return f"{count:,} transcript" + ("" if count == 1 else "s")


@dataclass(frozen=True)
class TagChoice:
    add: tuple[str, ...]
    remove: tuple[str, ...]


class EditTags(ModalScreen[TagChoice | None]):
    """The tags of one or more transcripts. Only what you change is saved."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = CSS.format("EditTags")

    def __init__(self, sources, names):
        super().__init__()
        self.sources = sources
        self.names = {fold(name): name for name in order(names)}
        self.before = {}
        for key, name in self.names.items():
            having = sum(name in source.tags for source in sources)
            self.before[key] = (
                ALL if having == len(sources) else SOME if having else NONE
            )
        self.now = dict(self.before)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(f"Tags for {transcripts(len(self.sources))}", id="tag-title")
            yield Input(
                placeholder="Add a tag, then Enter",
                suggester=SuggestFromList(self.names.values(), case_sensitive=False),
                id="tag-input",
            )
            hint = "Right completes a tag. Enter with nothing typed saves."
            if any(source.video_id for source in self.sources):
                hint += " All languages of a video share its tags."
            yield Static(hint, id="tag-hint", markup=False)
            yield CheckList(id="tag-list", markup=False, compact=True)
            yield Static("", id="tag-problem", markup=False)
            with Horizontal():
                yield Button("Save tags", id="tag-save", variant="primary")
                yield Button("Cancel", id="tag-cancel")

    def on_mount(self):
        self.show_tags()
        self.query_one("#tag-input").focus()

    def show_tags(self, key=None):
        options = self.query_one(CheckList)
        keys = [fold(name) for name in order(self.names.values())]
        options.clear_options().add_options(
            Option(Text(f"{self.now[k]} {self.names[k]}"), id=f"tag-{n}")
            for n, k in enumerate(keys)
        )
        self.keys = keys
        if keys:
            options.highlighted = keys.index(key) if key in keys else 0

    @on(OptionList.OptionSelected, "#tag-list")
    def toggle(self, event):
        key = self.keys[event.option_index]
        # A tag that only some have can go to all, to none, and back to some.
        steps = [ALL, NONE] + [SOME] * (self.before[key] == SOME)
        self.now[key] = steps[(steps.index(self.now[key]) + 1) % len(steps)]
        self.show_tags(key)

    def add_typed(self):
        """Check the typed tags in the list. False if one of them can't be a tag."""
        control = self.query_one("#tag-input", Input)
        problem = self.query_one("#tag-problem", Static)
        try:
            typed = [clean(t) for t in re.split("[,，]", control.value) if t.strip()]
        except Failure as exc:
            problem.update(str(exc))
            control.focus()
            return False
        problem.update("")
        control.value = ""
        for name in typed:
            key = fold(name)
            self.names.setdefault(key, name)
            self.before.setdefault(key, NONE)
            self.now[key] = ALL
        if typed:
            self.show_tags(fold(typed[-1]))
        return True

    @on(Input.Submitted, "#tag-input")
    def submitted(self, event):
        if event.value.strip():
            self.add_typed()
        else:
            self.save()

    @on(Button.Pressed, "#tag-save")
    def save(self):
        if not self.add_typed():
            return
        changed = [key for key in self.names if self.now[key] != self.before[key]]
        self.dismiss(
            TagChoice(
                tuple(self.names[key] for key in changed if self.now[key] == ALL),
                tuple(self.names[key] for key in changed if self.now[key] == NONE),
            )
        )

    @on(Button.Pressed, "#tag-cancel")
    def action_cancel(self):
        self.dismiss(None)


class ManageTags(ModalScreen[tuple[str, str] | None]):
    """Choose a tag and its new name."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = CSS.format("ManageTags")

    def __init__(self, counts):
        super().__init__()
        self.counts = counts
        self.names = order(counts)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Rename or merge tags", id="tag-title")
            yield Static(
                "Choose a tag, then type its new name. The name of another tag merges them.",
                id="tag-hint",
                markup=False,
            )
            yield OptionList(
                *(
                    Option(Text(f"{name} · {transcripts(self.counts[name])}"))
                    for name in self.names
                ),
                id="tag-list",
                markup=False,
                compact=True,
            )
            yield Input(id="tag-input", placeholder="New name")
            yield Static("", id="tag-problem", markup=False)
            with Horizontal():
                yield Button("Rename", id="tag-save", variant="primary")
                yield Button("Cancel", id="tag-cancel")

    def on_mount(self):
        options = self.query_one(OptionList)
        options.highlighted = 0
        options.focus()

    @on(OptionList.OptionHighlighted, "#tag-list")
    def highlight(self, event):
        self.query_one("#tag-input", Input).value = self.names[event.option_index]
        self.query_one("#tag-problem", Static).update("")

    @on(OptionList.OptionSelected, "#tag-list")
    def edit(self):
        self.query_one("#tag-input").focus()

    @on(Input.Submitted, "#tag-input")
    @on(Button.Pressed, "#tag-save")
    def save(self):
        old = self.names[self.query_one(OptionList).highlighted]
        try:
            new = clean(self.query_one("#tag-input", Input).value)
        except Failure as exc:
            self.query_one("#tag-problem", Static).update(str(exc))
            return
        self.dismiss((old, new) if new != old else None)

    @on(Button.Pressed, "#tag-cancel")
    def action_cancel(self):
        self.dismiss(None)
