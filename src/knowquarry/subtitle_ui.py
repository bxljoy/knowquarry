"""Shared subtitle language choice; unrelated to the learning-note language."""

from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Input, Label, Select

from .youtube import DEFAULT_LANGUAGE, subtitle_language


class SubtitleLanguage(Vertical):
    DEFAULT_CSS = "SubtitleLanguage { height: auto; }"

    def __init__(self, language=DEFAULT_LANGUAGE):
        super().__init__()
        self.language = language

    def compose(self) -> ComposeResult:
        yield Label("Subtitle language")
        choice = (
            "original"
            if self.language is None
            else "en"
            if self.language == "en"
            else "other"
        )
        yield Select(
            [
                ("English (Recommended)", "en"),
                ("Original language", "original"),
                ("Other language…", "other"),
            ],
            value=choice,
            allow_blank=False,
            id="subtitle-choice",
        )
        yield Input(
            value=self.language if choice == "other" else "",
            placeholder="Language tag, e.g. fr or pt-BR",
            id="subtitle-other",
        )

    def on_mount(self):
        self.update_input()

    @on(Select.Changed, "#subtitle-choice")
    def update_input(self):
        self.query_one(Input).display = self.query_one(Select).value == "other"

    def selected_language(self):
        choice = self.query_one(Select).value
        if choice == "other":
            value = self.query_one(Input).value.strip()
            # An empty custom choice must not become Original.
            return subtitle_language(value or "?")
        return subtitle_language(choice)
