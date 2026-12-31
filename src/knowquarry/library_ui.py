"""Browse one workspace and analyze one transcript at a time."""

import asyncio
import threading
from dataclasses import replace
from pathlib import Path
from time import monotonic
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

from . import batch, engines, services, youtube
from .analysis_ui import AnalysisChoice
from .archive import Failure
from .batch_ui import PROBLEMS, Ask, brief, open_batch
from .library_filter import Dates, LibraryFilter, Sort, shown, tag_counts
from .library_filter_ui import FilterLibrary
from .library_manage_ui import (
    ALL,
    ChooseTranscripts,
    ConfirmRemoval,
    language_cell,
    language_options,
    language_width,
    title_text,
)
from .notes_ui import EvidenceScreen, NoteReader
from .subscriptions_ui import SubscriptionsScreen
from .subtitle_ui import SubtitleLanguage
from .tags import TagExists, Tags
from .tags_ui import EditTags, ManageTags, transcripts
from .tools_ui import YouTubeSetupScreen, ready
from .transcript_ui import TranscriptReader

NO_MATCH = "No transcripts match these filters. Press f to change them."
UNLISTED = (
    "The saved transcripts could not be read. Check access to the workspace folder."
)


def source_label(title):
    # Keep a transcript title from injecting lines into the consent summary.
    label = " ".join("".join(c if c.isprintable() else " " for c in title).split())
    if len(label) > 120:
        return label[:119] + "…"
    return label or "Untitled transcript"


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


ACQUIRE_NOTICE = (
    "KnowQuarry runs the yt-dlp installed on this computer to fetch subtitles only: no "
    "video or audio, no sign-in, cookies or proxies. Use it only for videos you have "
    "permission to acquire and use. YouTube's Terms restrict downloading and automated "
    "access, and this tool doesn't settle that question for you (ADR 0006). The subtitles "
    "stay on this computer; analysis is a separate step that asks first."
)


class AcquireScreen(ModalScreen[dict | None]):
    """Fetch one video's subtitles. Cancelable; never starts an analysis."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    AcquireScreen { align: center middle; }
    AcquireScreen > Vertical { width: 90%; max-width: 90; height: auto; max-height: 90%; border: round $accent; padding: 0 1; background: $surface; }
    AcquireScreen VerticalScroll { height: auto; }
    AcquireScreen Input { height: 3; }
    AcquireScreen #acquire-error { color: $error; }
    """

    def __init__(self, workspace, video_id=None):
        super().__init__()
        self.workspace = workspace
        self.video_id = video_id
        self.cancel = None
        self.started = None

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(
                "Reacquire YouTube subtitles"
                if self.video_id
                else "Add subtitles from a YouTube video",
                classes="title",
            )
            with VerticalScroll():
                yield Static(ACQUIRE_NOTICE, id="acquire-notice", markup=False)
                if self.video_id:
                    yield Static(
                        "The existing transcript and notes will stay in the Library."
                    )
                yield Input(
                    value=youtube.watch_url(self.video_id) if self.video_id else "",
                    disabled=self.video_id is not None,
                    placeholder="YouTube video URL or ID",
                    id="acquire-url",
                )
                yield SubtitleLanguage()
            yield Static("", id="acquire-status", markup=False)
            yield Static("", id="acquire-error", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="acquire-cancel")
                yield Button("Fetch subtitles", id="acquire-confirm", variant="primary")

    def on_mount(self):
        self.progress = self.set_interval(1, self.show_progress, pause=True)
        self.query_one("#subtitle-choice" if self.video_id else "#acquire-url").focus()

    @property
    def busy(self):
        return self.cancel is not None

    def show_progress(self):
        if self.started is not None:
            self.query_one("#acquire-status", Static).update(
                f"Fetching subtitles with yt-dlp… {int(monotonic() - self.started)} s elapsed"
            )

    @on(Button.Pressed, "#acquire-cancel")
    def action_cancel(self):
        if self.busy:
            self.cancel.set()
            self.query_one("#acquire-status", Static).update("Canceling…")
        else:
            self.dismiss(None)

    @on(Input.Submitted)
    @on(Button.Pressed, "#acquire-confirm")
    def start(self):
        if self.busy:
            return
        url = self.query_one("#acquire-url", Input).value.strip()
        try:
            youtube.video_id(url)
            language = self.query_one(SubtitleLanguage).selected_language()
        except Failure as exc:
            self.query_one("#acquire-error", Static).update(str(exc))
            return
        self.query_one("#acquire-error", Static).update("")
        self.cancel = threading.Event()
        self.started = monotonic()
        for selector in ("#acquire-url", "SubtitleLanguage", "#acquire-confirm"):
            self.query_one(selector).disabled = True
        self.show_progress()
        self.progress.resume()
        self.fetch(youtube.Request(url, language), self.cancel)

    @work(thread=True)
    def fetch(self, request, cancel):
        try:
            outcome = services.acquire_video(self.workspace, request, cancel=cancel)
        except Failure as exc:
            outcome, message = None, str(exc)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            outcome, message = None, "Invalid data or inaccessible workspace."
        else:
            message = ""
        self.app.call_from_thread(self.finished, outcome, message, cancel.is_set())

    def finished(self, outcome, message, canceled):
        self.progress.pause()
        self.cancel = self.started = None
        if outcome is not None:
            self.dismiss(outcome)
            return
        if canceled:
            self.dismiss(None)
            return
        for selector in ("#acquire-url", "SubtitleLanguage", "#acquire-confirm"):
            self.query_one(selector).disabled = (
                selector == "#acquire-url" and self.video_id is not None
            )
        self.query_one("#acquire-status", Static).update("")
        self.query_one("#acquire-error", Static).update(message)


class ConfirmAnalysis(ModalScreen[services.AnalysisRequest | Path | None]):
    """Review one analysis. Returns what to send, or the matching note that exists."""

    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ConfirmAnalysis { align: center middle; }
    ConfirmAnalysis > Vertical { width: 90%; max-width: 80; height: 90%; border: round $warning; padding: 0 1; background: $surface; }
    ConfirmAnalysis VerticalScroll { height: 1fr; }
    ConfirmAnalysis #consent-title { text-style: bold; height: 1; }
    """

    def __init__(self, source, config):
        super().__init__()
        self.source = source
        self.config = config
        self.reviewed = None

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Send this transcript for analysis?", id="consent-title")
            with VerticalScroll():
                yield AnalysisChoice(self.config)
                yield Static("", id="consent-status", markup=False)
                yield Static("", id="consent-details", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="consent-cancel")
                yield Button(
                    "Send transcript",
                    id="consent-send",
                    variant="warning",
                    disabled=True,
                )

    def on_mount(self):
        self.query_one("#consent-cancel", Button).focus()

    @property
    def choice(self):
        return self.query_one(AnalysisChoice)

    @on(AnalysisChoice.Changed)
    def check(self):
        # What was shown no longer applies, so it can't be confirmed either.
        self.reviewed = None
        self.query_one("#consent-send", Button).disabled = True
        self.query_one("#consent-details", Static).update("")
        self.workers.cancel_group(self, "review")
        self.status(self.choice.problem())
        if (settings := self.choice.settings()) is not None:
            self.prepare(settings)

    @work(exclusive=True, group="review")
    async def prepare(self, settings):
        try:
            found = await asyncio.to_thread(
                batch.review,
                self.config.workspace,
                (self.source.source_id,),
                settings,
                batch.Policy.CURRENT,
            )
        except PROBLEMS as exc:
            self.status(
                str(exc)
                if isinstance(exc, Failure)
                else "Could not read the workspace."
            )
            return
        self.show(found)

    def status(self, text):
        line = self.query_one("#consent-status", Static)
        line.update(f"! {text}\n" if text else "")

    def show(self, found):
        (item,) = found.items
        self.reviewed = found
        existing = item.outcome == "cached"
        button = self.query_one("#consent-send", Button)
        button.label = "Open existing note" if existing else "Send transcript"
        button.disabled = not (
            existing or (item.outcome == "send" and self.choice.ready)
        )
        if existing:
            self.status("")
            text = (
                "A note made with exactly these settings already exists. "
                "Nothing will be sent."
            )
        elif item.outcome == "excluded":
            self.status(f"This transcript can't be analyzed. {item.reason}")
            text = "Nothing will be sent."
        else:
            terms = engines.ENGINES[found.settings.provider].terms
            text = f"Transcript text and caption metadata will be sent. {terms}"
            if item.noted:
                text += (
                    "\n\nThis transcript already has a note made with other settings. "
                    "That note is kept, and a new one is added."
                )
        self.query_one("#consent-details", Static).update(
            f"{text}\n\n"
            f"Transcript: {source_label(self.source.title)}\n"
            f"Archive ID: {self.source.source_id[6:18]}\n"
            f"{engines.requested(found.settings)}"
        )

    @on(Button.Pressed, "#consent-cancel")
    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#consent-send")
    def confirm(self):
        # Only exactly what is shown, even if the choice has just changed.
        if (
            self.reviewed is None
            or self.query_one("#consent-send", Button).disabled
            or self.reviewed.settings != self.choice.settings()
        ):
            return
        (item,) = self.reviewed.items
        if item.outcome == "cached":
            folder = self.config.workspace.resolve() / "analyses" / item.source_id[6:]
            self.dismiss(folder / item.key / "learning-notes.md")
        else:
            self.dismiss(self.reviewed.settings.request(item.source_id))


class LibraryMenu(ModalScreen[str | None]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    LibraryMenu { align: center middle; }
    LibraryMenu > Vertical { width: 90%; max-width: 52; height: auto; max-height: 92%; border: round $accent; padding: 0 2; background: $surface; }
    LibraryMenu VerticalScroll { height: auto; max-height: 65vh; }
    LibraryMenu Button { width: 100%; }
    """

    def __init__(self, title, actions):
        super().__init__()
        self.title = title
        self.actions = actions

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title, classes="title")
            with VerticalScroll():
                for action, label in self.actions:
                    yield Button(label, id=f"library-{action}")
            yield Button("Cancel", id="library-menu-cancel")

    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed)
    def choose(self, event):
        action = event.button.id.removeprefix("library-")
        self.dismiss(None if action == "menu-cancel" else action)


class LibraryScreen(Screen):
    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("slash", "search", "Search", key_display="/"),
        Binding("f", "filter", "Filter"),
        Binding("e", "evidence", "Find evidence"),
        Binding("a", "ask", "Ask"),
        Binding("t", "tags", "Tags"),
        Binding("space", "mark", "Mark"),
    ]
    DEFAULT_CSS = """
    LibraryScreen > Vertical { padding: 0 2; }
    LibraryScreen DataTable { height: 1fr; overflow-x: hidden; }
    LibraryScreen #library-filters { height: 3; }
    LibraryScreen #library-language { height: 3; width: 1fr; }
    LibraryScreen #library-filter { width: auto; min-width: 0; }
    LibraryScreen #library-shown { height: 1; color: $text-muted; }
    LibraryScreen #library-status { height: auto; margin: 1 0; }
    LibraryScreen #library-batch { height: 1; color: $text-muted; }
    LibraryScreen .buttons Button { width: auto; min-width: 0; }
    """

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.sources = []
        self.visible_sources = []
        self.results = {}
        self.running = None
        self.batch_notes = 0
        self.unlisted = 0
        self.filter = LibraryFilter()
        self.marked = set()  # Rows to tag together. Only rows in view stay marked.
        self.tag_problem = ""

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            yield Label("Transcript Library", classes="title")
            with Horizontal(id="library-filters"):
                yield Select(
                    language_options([]),
                    value=ALL,
                    allow_blank=False,
                    id="library-language",
                    tooltip="Subtitle language filter",
                )
                yield Button("Filter & sort", id="library-filter", tooltip="f")
            yield Static("", id="library-shown", markup=False)
            yield DataTable(id="sources", cursor_type="row")
            yield Static("", id="library-status", markup=False)
            yield Static("", id="library-batch", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Add transcripts", id="library-add")
                yield Button("Read transcript", id="library-read")
                yield Button("More actions", id="library-more")
            with Horizontal(classes="buttons"):
                yield Button("Open note", id="library-open", variant="primary")
                yield Button("Analyze with AI", id="library-analyze", variant="primary")
                yield Button("Ask", id="library-ask")
        yield Footer()

    def on_mount(self):
        self.filter = self.saved_filters().get(self.config.workspace, self.filter)
        self.refresh_sources()
        self.progress = self.set_interval(1, self.show_progress, pause=True)
        self.batch_changed()

    def batch_changed(self):
        """Follow a running batch: one line, and its notes as they are finished."""
        session = self.app.batch_for(self.config.workspace)
        current = session.batch if session else None
        line = self.query_one("#library-batch", Static)
        line.update(brief(current) if self.app.batch_running else "")
        line.display = self.app.batch_running
        done = current.count(batch.ItemState.COMPLETED) if current else 0
        if done != self.batch_notes:
            self.batch_notes = done
            message = self.query_one("#library-status", Static).content
            self.refresh_sources()
            self.status(message)
        self.update_buttons()

    @property
    def busy(self):
        return self.running is not None

    def status(self, text):
        line = self.query_one("#library-status", Static)
        line.update(text)
        # An empty line and its margins would take three rows from a short terminal.
        line.display = bool(text)

    def refresh_sources(self, select=None):
        chosen = self.selection()
        selected = select or (chosen.source_id if chosen else None)
        try:
            self.sources = services.list_sources(self.config.workspace)
            self.unlisted = services.unlisted_sources(
                self.config.workspace, self.sources
            )
        except Failure as exc:
            self.sources, self.unlisted = [], 0
            self.status(str(exc))
        except (OSError, RuntimeError):
            self.sources, self.unlisted = [], 0
            self.status("Could not read the workspace library.")
        else:
            self.status(
                ""
                if self.sources
                else UNLISTED
                if self.unlisted
                else "No transcripts yet. Import a local file or fetch YouTube subtitles to get started."
            )
        self.read_tags()
        if self.tag_problem:
            said = str(self.query_one("#library-status", Static).content)
            self.status(f"{said} {self.tag_problem}".strip())
        # A value no longer in the Library, such as a deleted channel, stops filtering.
        self.filter = self.filter.keeps(self.sources)
        chosen = next((s for s in self.sources if s.source_id == selected), None)
        if select and chosen and not self.filter.matches(chosen, self.note_for):
            # Show the newly imported or reacquired archive. Keep the order.
            self.filter = LibraryFilter(sort=self.filter.sort)
            self.status("Filters were cleared to show this transcript.")
        self.remember_filter()
        control = self.query_one("#library-language", Select)
        options = language_options(self.sources)
        with control.prevent(Select.Changed):
            control.set_options(options)
            control.value = self.filter.language
            # An unchanged value keeps its old label, so redraw it with the new count.
            control.mutate_reactive(Select.value)
        self.render_sources(selected)

    def read_tags(self):
        """Join the saved tags. If they can't be read, the Library works without them."""
        try:
            tags = services.library_tags(self.config.workspace)
        except (Failure, OSError, RuntimeError) as exc:
            tags, self.tag_problem = Tags(), str(exc)
        else:
            self.tag_problem = ""
        self.sources = tags.join(self.sources)

    def saved_filters(self):
        """The Library's filters for each workspace, kept until KnowQuarry quits."""
        return vars(self.app).setdefault("_library_filters", {})

    def remember_filter(self):
        self.saved_filters()[self.config.workspace] = self.filter

    @on(Select.Changed, "#library-language")
    def apply_language(self, event):
        self.filter = replace(self.filter, language=event.value)
        self.remember_filter()
        self.rerender()

    def rerender(self):
        source = self.selection()
        self.render_sources(source.source_id if source else None)

    def on_resize(self):
        # A short terminal drops the spacing, so the list keeps a few rows.
        # Set here, because the app's stylesheet takes precedence over this screen's.
        spacing = (0, 0) if self.size.height < 28 else (1, 0)
        for part in self.query(".title, .buttons"):
            part.styles.margin = spacing
        if self.is_mounted:
            self.rerender()

    @on(Button.Pressed, "#library-filter")
    def action_filter(self):
        if self.busy or not self.sources:
            return
        self.app.push_screen(
            FilterLibrary(self.sources, self.filter, self.note_for), self.filtered
        )

    def filtered(self, chosen):
        if chosen is None:
            return
        self.filter = chosen
        self.remember_filter()
        control = self.query_one("#library-language", Select)
        with control.prevent(Select.Changed):
            control.value = chosen.language
        self.rerender()

    def render_sources(self, select):
        table = self.query_one("#sources", DataTable)
        self.visible_sources = self.filter.apply(self.sources, self.note_for)
        self.marked &= {source.source_id for source in self.visible_sources}
        self.show_counts()
        table.clear(columns=True)
        # Reserve cell padding, the fixed columns, and the vertical scrollbar.
        lang_width = language_width(self.sources)
        # Dates matter only when they order or narrow the list.
        # A narrow terminal keeps the room for titles.
        dated = self.size.width >= 80 and (
            self.filter.sort is not Sort.TITLE or self.filter.dates is not Dates.ANY
        )
        date_width = 10 if dated else 0
        title_width = max(
            5,
            self.size.width
            - 4
            - lang_width
            - 8
            - 12
            - 8
            - 2
            - (date_width + 2) * dated,
        )
        tag_width = 16
        # Tags have a column only where titles keep enough room. Press t to see them.
        tagged = title_width >= 40 and any(source.tags for source in self.sources)
        title_width -= (tag_width + 2) * tagged
        table.add_column("Language", width=lang_width)
        self.title_width = title_width
        table.add_column("Title", width=title_width, key="title")
        if dated:
            table.add_column("Published", width=date_width)
        if tagged:
            table.add_column("Tags", width=tag_width)
        table.add_column("Captions", width=8)
        table.add_column("Note", width=12)
        target = 0
        for index, source in enumerate(self.visible_sources):
            result = self.note_for(source)
            if result is None:
                note = "—"
            elif result.runtime == engines.PREVIEW:
                note = "Old preview"
            else:
                note = "Partial note" if result.coverage == "partial" else "Ready"
            lang = Text(language_cell(source.language))
            lang.truncate(lang_width, overflow="ellipsis")
            published = source.published_on.isoformat() if source.published_on else "—"
            tags = Text(", ".join(source.tags) or "—")
            tags.truncate(tag_width, overflow="ellipsis")
            table.add_row(
                lang,
                self.title_cell(source),
                *([published] if dated else []),
                *([tags] if tagged else []),
                source.caption_type,
                Text(note),
                key=source.source_id,
            )
            if source.source_id == select:
                target = index
        if self.visible_sources:
            table.move_cursor(row=target)
        self.update_buttons()

    def title_cell(self, source):
        mark = "✓ " if source.source_id in self.marked else ""
        title = Text(mark + title_text(source.title))
        title.truncate(self.title_width, overflow="ellipsis")
        return title

    def show_counts(self):
        parts = [shown(len(self.visible_sources), len(self.sources))]
        if described := self.filter.describe():
            parts.append(described)
        if self.unlisted:
            parts.append(f"{self.unlisted:,} unreadable, not listed")
        if self.tag_problem:
            parts.append("tags unavailable")
        if self.marked:
            parts.insert(0, f"{len(self.marked):,} marked for tags")
        line = self.query_one("#library-shown", Static)
        known = self.sources or self.unlisted or self.tag_problem
        line.update(" · ".join(parts) if known else "")
        status = self.query_one("#library-status", Static)
        if self.sources and not self.visible_sources:
            self.status(NO_MATCH)
        elif NO_MATCH in str(status.content):
            self.status("")

    def selection(self):
        row = self.query_one("#sources", DataTable).cursor_row
        return (
            self.visible_sources[row] if 0 <= row < len(self.visible_sources) else None
        )

    def action_mark(self):
        source = self.selection()
        # Space marks a row only in the list, not from a button or another control.
        if source is None or not self.query_one("#sources").has_focus:
            return
        self.marked ^= {source.source_id}
        table = self.query_one("#sources", DataTable)
        table.update_cell(source.source_id, "title", self.title_cell(source))
        self.show_counts()

    def to_tag(self):
        """The marked rows, or else the current one."""
        if self.marked:
            return [s for s in self.visible_sources if s.source_id in self.marked]
        return [source] if (source := self.selection()) else []

    def action_tags(self):
        self.reload_tags()  # Another window may have changed them.
        sources = self.to_tag()
        if self.tag_problem:
            self.status(self.tag_problem)
        elif sources:
            self.app.push_screen(
                EditTags(sources, tag_counts(self.sources)),
                lambda choice: self.save_tags(sources, choice),
            )

    def reload_tags(self):
        self.read_tags()
        self.show_filter(self.filter.keeps(self.sources))

    def show_filter(self, chosen):
        self.filter = chosen
        self.remember_filter()
        self.rerender()

    def save_tags(self, sources, choice):
        if choice is None:
            return
        if not (choice.add or choice.remove):
            self.status("No tags were changed.")
            return
        try:
            services.change_tags(
                self.config.workspace,
                sources,
                choice.add,
                choice.remove,
                listed=self.sources,
            )
        except (Failure, OSError, RuntimeError) as exc:
            self.status(str(exc))
            return
        self.marked.clear()
        self.reload_tags()
        saved = f"Tags saved for {transcripts(len(sources))}."
        self.status(saved if self.visible_sources else f"{saved} {NO_MATCH}")

    def manage_tags(self):
        self.reload_tags()
        if self.tag_problem:
            self.status(self.tag_problem)
        elif counts := tag_counts(self.sources):
            self.app.push_screen(
                ManageTags(counts), lambda names: names and self.rename_tag(*names)
            )

    def rename_tag(self, old, new, merge=False):
        try:
            name = services.rename_tag(
                self.config.workspace, old, new, merge=merge, listed=self.sources
            )
        except TagExists as exc:
            self.app.push_screen(
                Ask(
                    "Merge two tags?",
                    f"{exc} Everything tagged {old} will be tagged {exc.name} instead. "
                    "This can't be undone.",
                    [("merge", "Merge tags")],
                    "Keep both",
                ),
                lambda choice: choice and self.rename_tag(old, new, merge=True),
            )
            return
        except (Failure, OSError, RuntimeError) as exc:
            self.status(str(exc))
            return
        if self.filter.tag == old:
            self.filter = replace(self.filter, tag=name)
        self.reload_tags()
        self.status(f"The tag {old} is now {name}.")

    def note_for(self, source):
        return self.results.get(source.source_id, source.note)

    @on(DataTable.RowHighlighted, "#sources")
    def update_buttons(self):
        source = self.selection()
        for control in ("#library-language", "#library-filter"):
            self.query_one(control).disabled = self.busy or not self.sources
        for action in ("add", "more", "ask"):
            self.query_one(f"#library-{action}", Button).disabled = self.busy
        self.query_one("#library-read", Button).disabled = self.busy or source is None
        note = self.note_for(source) if source else None
        note_ready = note is not None
        open_note = self.query_one("#library-open", Button)
        open_note.disabled = self.busy or not note_ready
        open_note.display = note_ready
        study = self.query_one("#library-analyze", Button)
        study.disabled = self.busy or self.app.batch_running or source is None
        study.display = source is not None
        real = note_ready and note.runtime != engines.PREVIEW
        study.variant = "default" if real else "primary"
        self.query_one("#library-add", Button).variant = (
            "primary" if source is None else "default"
        )

    @on(Button.Pressed, "#library-add")
    def add_transcripts(self):
        if not self.busy:
            self.app.push_screen(
                LibraryMenu(
                    "Add transcripts",
                    [
                        ("import", "Import a local file"),
                        ("youtube", "Fetch one YouTube video"),
                        ("subscriptions", "YouTube subscriptions"),
                    ],
                ),
                self.run_menu_action,
            )

    @on(Button.Pressed, "#library-more")
    def more_actions(self):
        if self.busy:
            return
        active = self.app.batch_running  # Analysis and deletion wait for the batch.
        actions = [("batch", "View batch" if active else "Analyze several transcripts")]
        if self.selection():
            actions.append(("tags", "Tags…"))
        if any(source.tags for source in self.sources):
            actions.append(("manage-tags", "Rename or merge tags"))
        if source := self.selection():
            if self.note_for(source):
                actions.append(("evidence", "Evidence details"))
                if not active:
                    actions.append(("delete-note", "Delete learning note"))
            actions.append(("reveal", "Reveal transcript in file browser"))
            if source.video_id:
                actions.append(("reacquire", "Reacquire subtitles in another language"))
            if not active:
                actions.extend(
                    [
                        ("delete-source", "Delete transcript and analyses"),
                        ("delete-many", "Select transcripts to delete…"),
                    ]
                )
        actions.append(("back", "Back to Dashboard"))
        self.app.push_screen(
            LibraryMenu("More Library actions", actions), self.run_menu_action
        )

    def run_menu_action(self, action):
        if action:
            {
                "batch": self.open_batch,
                "tags": self.action_tags,
                "manage-tags": self.manage_tags,
                "import": self.choose_import,
                "youtube": self.choose_youtube,
                "subscriptions": self.open_subscriptions,
                "evidence": self.open_evidence,
                "reveal": self.reveal_source,
                "reacquire": self.reacquire_source,
                "delete-note": self.ask_delete_note,
                "delete-source": self.ask_delete_source,
                "delete-many": self.choose_deletion,
                "back": self.action_back,
            }[action]()

    def open_batch(self):
        try:
            if not open_batch(self.app, self.config):
                self.offer_setup()
        except PROBLEMS as exc:
            self.status(
                str(exc)
                if isinstance(exc, Failure)
                else "Could not read the workspace."
            )

    def reveal_source(self):
        if source := self.selection():
            try:
                services.reveal_source(self.config.workspace, source.source_id)
            except (Failure, OSError) as exc:
                self.status(str(exc))

    def reacquire_source(self):
        if (source := self.selection()) and source.video_id:
            self.check_youtube(source.video_id)

    def ask_delete_note(self):
        if not (source := self.selection()):
            return
        try:
            notes = services.source_notes(self.config.workspace, source.source_id)
        except (Failure, OSError) as exc:
            self.status(str(exc))
            return
        if not notes:
            self.status("No saved learning note is available for this transcript.")
            return

        def review(note):
            title = f"{source_label(source.title)} · {engines.maker(note.runtime)} · {note.modified:%Y-%m-%d %H:%M}"
            self.app.push_screen(
                ConfirmRemoval([title], note=True),
                lambda ok: self.apply_removal(ok, (source.source_id,), note.path),
            )

        if len(notes) == 1:
            review(notes[0])
        else:
            self.app.push_screen(
                LibraryMenu(
                    "Choose a learning note to delete",
                    [
                        (
                            str(i),
                            Text(
                                f"{note.modified:%Y-%m-%d %H:%M} · {engines.maker(note.runtime)} · {note.path.parent.name[:8]}"
                            ),
                        )
                        for i, note in enumerate(notes)
                    ],
                ),
                lambda action: (
                    review(notes[int(action)]) if action is not None else None
                ),
            )

    def ask_delete_source(self):
        if source := self.selection():
            self.review_deletion((source.source_id,))

    def choose_deletion(self):
        self.app.push_screen(ChooseTranscripts(self.sources), self.review_deletion)

    def review_deletion(self, ids):
        if ids:
            try:
                reviewed = services.preview_source_removal(self.config.workspace, ids)
            except Failure as exc:
                self.status(str(exc))
                return
            self.app.push_screen(
                ConfirmRemoval(reviewed),
                lambda ok: self.apply_removal(ok, ids, reviewed=reviewed),
            )

    def apply_removal(self, confirmed, ids, note=None, *, reviewed=None):
        if not confirmed:
            return
        try:
            if note:
                trash = services.remove_note(self.config.workspace, note)
            else:
                trash = services.remove_sources(
                    self.config.workspace, ids, reviewed=reviewed
                )
        except (Failure, OSError) as exc:
            self.status(str(exc))
            return
        for sid in ids:
            self.results.pop(sid, None)
        self.refresh_sources(select=ids[0] if note else None)
        self.status(f"Moved to Library Trash ({trash.parent.name}/{trash.name}).")

    def open_subscriptions(self):
        self.app.push_screen(
            SubscriptionsScreen(self.config.workspace), lambda _: self.refresh_sources()
        )

    @on(Button.Pressed, "#library-read")
    def read_transcript(self):
        source = self.selection()
        if source and not self.busy:
            self.app.push_screen(
                TranscriptReader(self.config.workspace, source.source_id)
            )

    def action_back(self):
        if not self.busy:
            self.dismiss()

    def action_search(self):
        if not self.busy:
            self.app.action_search()

    def action_evidence(self):
        if not self.busy:
            self.app.action_evidence()

    @on(Button.Pressed, "#library-ask")
    def action_ask(self):
        if not self.busy:
            self.app.action_ask(from_filtered=self.filter.active)

    def choose_import(self):
        if not self.busy:
            self.app.push_screen(ImportScreen(self.config.workspace), self.after_import)

    def choose_youtube(self):
        if not self.busy:
            self.status("Checking yt-dlp…")
            self.check_youtube()

    @work(thread=True, exclusive=True, group="youtube-check")
    def check_youtube(self, video_id=None):
        tooling = self.app.probes.youtube()
        plan = self.app.probes.install_plan(tooling) if not ready(tooling) else None
        self.app.call_from_thread(self.youtube_checked, tooling, plan, video_id)

    def youtube_checked(self, tooling, plan, video_id):
        self.status("")
        if ready(tooling):
            self.open_acquire(video_id)
        else:
            # Same setup dialog as the wizard and dashboard; continue only once ready.
            self.app.push_screen(
                YouTubeSetupScreen("library", tooling, plan),
                lambda found: self.after_youtube_setup(found, video_id),
            )

    def after_youtube_setup(self, tooling, video_id):
        if ready(tooling):
            self.open_acquire(video_id)
        else:
            self.status("YouTube needs yt-dlp. Local imports work without it.")

    def open_acquire(self, video_id=None):
        self.app.push_screen(
            AcquireScreen(self.config.workspace, video_id), self.after_acquire
        )

    def after_acquire(self, outcome):
        if outcome is None:
            self.status("No subtitles were fetched.")
            return
        self.refresh_sources(outcome["source_id"])
        kind = "manual" if outcome["caption_type"] == "manual" else "automatic"
        if outcome["already_archived"]:
            self.status("These subtitles are already in the Library.")
        else:
            self.status(
                f"Added {kind} subtitles for {source_label(outcome['title'])}. "
                "Nothing was sent for analysis."
            )

    def after_import(self, source_id):
        if source_id is not None:
            self.refresh_sources(source_id)
            self.status("Transcript ready in the Library.")

    @on(Button.Pressed, "#library-analyze")
    def ask_consent(self):
        source = self.selection()
        if source is None or self.busy:
            return
        if self.config.runtime is None:
            self.offer_setup()
        else:
            self.app.push_screen(
                ConfirmAnalysis(source, self.config), self.after_consent
            )

    def offer_setup(self):
        """Nothing is chosen or sent for a user who has not set up an engine."""
        self.app.push_screen(
            Ask(
                "AI analysis is not set up",
                "Choose an AI engine in Settings first. Nothing was sent. Importing, "
                "reading and searching work without one.",
                [("settings", "Open Settings")],
                "Not now",
            ),
            lambda choice: self.dismiss(choice) if choice else None,
        )

    def after_consent(self, request):
        if request is None:
            self.status("Analysis canceled. No transcript was sent.")
        elif isinstance(request, Path):
            self.app.push_screen(NoteReader(self.config.workspace, request))
        else:
            self.start_analysis(request)

    def start_analysis(self, request):
        if self.busy or self.app.batch_running:
            return
        source = next(
            source for source in self.sources if source.source_id == request.source_id
        )
        name = engines.ENGINES[request.provider].name
        self.running = (
            monotonic(),
            f"Running {name} analysis for {source_label(source.title)}",
        )
        self.update_buttons()
        self.show_progress()
        self.progress.resume()
        self.run_analysis(request)

    def show_progress(self):
        if self.running is not None:
            started, message = self.running
            self.status(f"{message}… {int(monotonic() - started)} s elapsed")

    @work(thread=True)
    def run_analysis(self, request):
        try:
            outcome = services.analyze_source(self.config.workspace, request)
        except Failure as exc:
            outcome, message = None, str(exc)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            message = "Invalid data or inaccessible workspace."
            outcome, message = None, f"{message} {getattr(exc, 'notice', '')}".rstrip()
        else:
            message = "Study note ready. Choose Open note to read it."
            if outcome.coverage == "partial":
                message = (
                    "Partial note — some material may be missing. See Evidence details."
                )
            message = f"{message} {outcome.notice}".rstrip()
        self.app.call_from_thread(
            self.analysis_finished, request.source_id, outcome, message
        )

    def analysis_finished(self, source_id, outcome, message):
        self.progress.pause()
        self.running = None
        if outcome is not None:
            self.results[source_id] = outcome
        self.refresh_sources(source_id)
        self.status(message)

    @on(Button.Pressed, "#library-open")
    def open_note(self):
        source = self.selection()
        note = self.note_for(source) if source else None
        if self.busy or note is None:
            return
        self.app.push_screen(NoteReader(self.config.workspace, note.path))

    def open_evidence(self):
        source = self.selection()
        note = self.note_for(source) if source else None
        if not self.busy and note is not None:
            self.app.push_screen(EvidenceScreen(self.config.workspace, note.path))
