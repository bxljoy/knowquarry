"""Manage subscriptions and start the existing collection operation from Textual."""

import threading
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
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
)

from . import services
from .archive import Failure
from .collection import Mode, Preferences
from .subtitle_ui import SubtitleLanguage
from .tools_ui import YouTubeSetupScreen
from .youtube import AcquisitionError, Code

REASONS = {
    "cancelled": "Collection canceled. Completed transcripts are still in the Library.",
    "time_budget": "The operation reached its time limit. Saved work is kept.",
    "work_budget": "The operation reached its check limit. Unchecked candidates are saved.",
    "bot_check": "YouTube asked for a bot check. Collection stopped without a retry.",
    "rate_limited": "YouTube is rate-limiting this connection. Collection stopped; try later.",
    "access_denied": "YouTube refused access, or the channel identity changed. Collection stopped.",
    "login_required": "YouTube requires sign-in for this content. Collection stopped without signing in.",
    "unavailable": "YouTube made this content unavailable. Collection stopped.",
    "tool_missing": "yt-dlp was not found. Open YouTube setup to check dependencies.",
    "tool_outdated": "yt-dlp doesn't support a required option. Check YouTube setup.",
    "network": "Could not reach YouTube.",
    "timeout": "YouTube did not respond in time.",
    "no_subtitles": "No usable subtitles in the requested language.",
    "publication_date_unknown": "Publication date could not be verified.",
    "publication_date_in_future": "Publication date is in the future.",
    "shorts_status_unknown": "Could not determine whether this is a Short.",
    "live_status_unknown": "Could not determine livestream status.",
    "duration_unknown": "Duration required by a filter is missing.",
    "channel_identity_unverified": "Could not verify the video's channel.",
    "live_or_upcoming": "Active, upcoming or still-processing livestream.",
    "not_ready": "Livestream subtitles aren't ready yet.",
    "short": "Shorts excluded by preferences.",
    "outside_window": "Outside the discovery window.",
    "duration": "Outside the configured duration range.",
    "invalid_subtitle": "The subtitle file could not be read or normalized.",
    "extraction_failed": "Could not read YouTube metadata.",
}


def describe_reason(code):
    return REASONS.get(code, "Could not complete the YouTube request.")


def channel_label(row):
    return row["url"].removeprefix("https://www.youtube.com/")


class SubscriptionForm(ModalScreen[bool]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    SubscriptionForm { align: center middle; }
    SubscriptionForm > Vertical { width: 94%; max-width: 76; height: 94%; border: round $accent; padding: 0 1; background: $surface; }
    SubscriptionForm VerticalScroll { height: 1fr; }
    SubscriptionForm Horizontal { height: auto; }
    SubscriptionForm Button { width: 1fr; min-width: 0; }
    SubscriptionForm #subscription-error { color: $error; height: auto; }
    """

    def __init__(self, workspace, row=None):
        super().__init__()
        self.workspace = workspace
        self.row = row

    def compose(self) -> ComposeResult:
        prefs = Preferences(**self.row["preferences"]) if self.row else Preferences()
        with Vertical():
            yield Label(
                "Edit subscription" if self.row else "Add YouTube subscription",
                classes="title",
            )
            with VerticalScroll():
                yield Label("Channel URL or handle")
                yield Input(
                    value=self.row["url"] if self.row else "",
                    placeholder="https://www.youtube.com/@channel",
                    id="subscription-url",
                    disabled=self.row is not None,
                )
                yield Label("Subscription")
                yield Select(
                    [("Enabled", True), ("Paused", False)],
                    value=self.row["enabled"] if self.row else True,
                    allow_blank=False,
                    id="subscription-enabled",
                )
                yield Label("First scan lookback")
                yield Select(
                    [(f"{n} days", n) for n in (7, 14, 30)],
                    value=prefs.lookback_days,
                    allow_blank=False,
                    id="subscription-lookback",
                )
                yield SubtitleLanguage(prefs.language)
                yield Label("Minimum and maximum duration in seconds (optional)")
                yield Input(
                    str(prefs.min_duration) if prefs.min_duration is not None else "",
                    placeholder="No minimum",
                    id="subscription-min",
                )
                yield Input(
                    str(prefs.max_duration) if prefs.max_duration is not None else "",
                    placeholder="No maximum",
                    id="subscription-max",
                )
                yield Label("Shorts")
                yield Select(
                    [("Exclude Shorts", True), ("Include Shorts", False)],
                    value=prefs.exclude_shorts,
                    allow_blank=False,
                    id="subscription-shorts",
                )
                yield Label("Livestreams")
                yield Select(
                    [
                        ("Exclude active and upcoming", True),
                        ("Include active and upcoming if available", False),
                    ],
                    value=prefs.exclude_live,
                    allow_blank=False,
                    id="subscription-live",
                )
                yield Static(
                    "Completed livestream recordings can be collected like other videos."
                )
            yield Static("", id="subscription-error", markup=False)
            with Horizontal():
                yield Button("Cancel", id="subscription-cancel")
                yield Button(
                    "Save subscription", id="subscription-save", variant="primary"
                )

    @on(Button.Pressed, "#subscription-cancel")
    def action_cancel(self):
        self.dismiss(False)

    @on(Input.Changed)
    @on(Select.Changed)
    def clear_error(self):
        self.query_one("#subscription-error", Static).update("")

    @on(Button.Pressed, "#subscription-save")
    def save(self):
        def field(name):
            return self.query_one(f"#subscription-{name}", Input).value.strip()

        def choice(name):
            return self.query_one(f"#subscription-{name}", Select).value

        try:
            low, high = (
                int(field(name)) if field(name) else None for name in ("min", "max")
            )
            prefs = Preferences(
                choice("lookback"),
                self.query_one(SubtitleLanguage).selected_language(),
                low,
                high,
                choice("shorts"),
                choice("live"),
            )
            services.save_subscription(
                self.workspace, field("url"), prefs, enabled=choice("enabled")
            )
        except Failure as exc:
            self.query_one("#subscription-error", Static).update(str(exc))
        except ValueError:
            self.query_one("#subscription-error", Static).update(
                "Enter duration bounds as whole seconds, or leave them blank."
            )
        else:
            self.dismiss(True)


class RemoveSubscription(ModalScreen[bool]):
    BINDINGS: ClassVar = [Binding("escape", "cancel", "Keep subscription")]
    DEFAULT_CSS = """
    RemoveSubscription { align: center middle; }
    RemoveSubscription > Vertical { width: 88%; max-width: 70; height: auto; padding: 1 2; background: $surface; border: round $warning; }
    RemoveSubscription Horizontal { height: auto; }
    RemoveSubscription Button { width: 1fr; min-width: 0; }
    """

    def __init__(self, label):
        super().__init__()
        self.label = label

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(
                f"Remove {self.label}? Archived transcripts and notes will stay in the Library.",
                markup=False,
            )
            with Horizontal():
                yield Button("Keep subscription", id="keep-subscription")
                yield Button("Remove", id="remove-subscription", variant="warning")

    @on(Button.Pressed, "#keep-subscription")
    def action_cancel(self):
        self.dismiss(False)

    @on(Button.Pressed, "#remove-subscription")
    def confirm_remove(self):
        self.dismiss(True)


def summary_text(counts):
    historical = counts["mode"] == Mode.HISTORY
    lines = [
        f"Checked this operation: {counts['checked']} · Newly collected: {counts['completed']} · Already archived in scope: {counts['already_acquired']}",
        f"Excluded by preferences: {counts['excluded'] - counts['outside_window']} · Requested subtitles unavailable: {counts['unavailable']} · Failed: {counts['failed']}",
    ]
    if counts["outside_window"]:
        lines.append(f"Outside the verified date window: {counts['outside_window']}")
    if not historical:
        lines.append(
            f"Verified in-window videos: {counts['in_window']} · Entries enumerated this run: {counts['discovered']}"
        )
    if counts["review"] or counts["needs_attention"]:
        lines.append(
            f"Needs review or a later check: {counts['review'] + counts['needs_attention']}"
        )
    if not historical and counts["recent_deferred"]:
        lines.append(
            f"Potentially recent candidates still to check: {counts['recent_deferred']}"
        )
    lines.append(
        f"Historical candidates awaiting optional verification: {counts['historical_pending']}"
    )
    if incomplete := counts["incomplete_scans"]:
        lines.append(f"Incomplete listings: {incomplete}.")
    for issue in counts["scan_errors"]:
        lines.append(f"{channel_label(issue)}: {describe_reason(issue['code'])}")
    if reasons := counts["reasons"]:
        lines.extend(f"{n} × {describe_reason(code)}" for code, n in reasons.items())
    return "\n".join(lines)


OPERATION_LABELS = {
    Mode.SCAN: "Scan & Collect",
    Mode.CONTINUE: "Continue recent",
    Mode.HISTORY: "Verify more history",
}
OPERATION_HINTS = {
    Mode.SCAN: "Find and check recent uploads. Older unchecked candidates are saved separately.",
    Mode.CONTINUE: "Resume the saved recent candidates without another channel listing.",
    Mode.HISTORY: "Check saved historical candidates without another channel listing. Dates may still be unknown, and coverage is not exhaustive.",
}


class CollectionScreen(Screen[bool]):
    """One confirmation, then actual stage, cancellation and result. No estimate of percent."""

    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    CollectionScreen VerticalScroll { height: 1fr; padding: 0 2; }
    CollectionScreen Horizontal { height: auto; padding: 0 2; }
    CollectionScreen Button { width: 1fr; min-width: 0; margin-right: 1; }
    """

    def __init__(self, workspace, rows, url=None, mode=Mode.SCAN):
        super().__init__()
        self.workspace, self.rows, self.url = workspace, rows, url
        self.mode = mode
        self.expected_scopes = None
        self.continuation = None
        self.phase = "confirmation"
        self.cancel = threading.Event()
        self.started = None
        self.stage = "Preparing collection"
        self.timer = None
        self.setup_needed = False

    @property
    def busy(self):
        return self.phase in ("running", "canceling")

    def scope_text(self):
        rows = [
            row
            for row in self.rows
            if self.expected_scopes is None or row["url"] in self.expected_scopes
        ]
        return (
            f"{OPERATION_HINTS[self.mode]}\n\n"
            f"Channels in this run: {len(rows)}. Confirm only if you have permission to scan and collect eligible subtitles for this entire scope.\n\n"
            "No video, audio, or AI analysis. If permission covers only individual videos, use the Library’s single-video option or the CLI’s --video flag.\n\n"
            + "\n".join(
                f"• {channel_label(row)}"
                + (" (paused; this run only)" if not row["enabled"] else "")
                for row in rows
            )
        )

    def compose(self) -> ComposeResult:
        yield Header()
        with VerticalScroll():
            yield Label(
                OPERATION_LABELS[self.mode], id="collect-title", classes="title"
            )
            yield Static("", id="collect-stage", markup=False)
            yield Static(self.scope_text(), id="collect-scope", markup=False)
            yield Static("", id="collect-summary", markup=False)
        with Horizontal():
            yield Button("Back", id="collect-back")
            yield Button("Confirm & collect", id="collect-start", variant="primary")
            yield Button("Cancel collection", id="collect-cancel", variant="warning")
            yield Button("YouTube setup", id="collect-setup")
            yield Button("Continue recent", id="collect-continue", variant="primary")
            yield Button("Open Library", id="collect-library")
        yield Footer()

    def on_mount(self):
        self.timer = self.set_interval(1, self.elapsed, pause=True)
        self.update_actions()
        self.query_one("#collect-back", Button).focus()

    def update_actions(self):
        self.query_one("#collect-back").display = not self.busy
        self.query_one("#collect-start").display = self.phase == "confirmation"
        self.query_one("#collect-cancel").display = self.busy
        self.query_one("#collect-cancel").disabled = self.phase == "canceling"
        self.query_one("#collect-library").display = self.phase == "finished"
        self.query_one("#collect-continue").display = self.phase == "finished" and bool(
            self.continuation
        )
        self.query_one("#collect-setup").display = (
            self.phase == "finished" and self.setup_needed
        )

    def elapsed(self):
        if self.busy:
            stage = "Canceling collection" if self.phase == "canceling" else self.stage
            self.query_one("#collect-stage", Static).update(
                f"{stage}… {int(monotonic() - self.started)} s elapsed"
            )

    @on(Button.Pressed, "#collect-start")
    def start(self):
        if self.phase != "confirmation":
            return
        self.phase = "running"
        self.stage = "Preparing collection"
        self.started = monotonic()
        self.query_one("#collect-scope").display = False
        self.update_actions()
        self.query_one("#collect-cancel", Button).focus()
        self.elapsed()
        self.timer.resume()
        self.run_collection()

    @work(thread=True)
    def run_collection(self):
        def progress(stage, counts):
            self.app.call_from_thread(self.show_progress, stage, counts)

        try:
            result = services.collect_subtitles(
                self.workspace,
                url=self.url,
                mode=self.mode,
                expected_channels=tuple(row["url"] for row in self.rows),
                expected_scopes=self.expected_scopes,
                cancel=self.cancel,
                progress=progress,
            )
        except AcquisitionError as exc:
            self.app.call_from_thread(
                self.finish, None, describe_reason(exc.code), exc.code
            )
        except Failure as exc:
            self.app.call_from_thread(self.finish, None, str(exc))
        else:
            self.app.call_from_thread(self.finish, result, None)

    def show_progress(self, stage, counts):
        self.stage = {
            "scanning": "Scanning channels",
            "planning": "Preparing saved candidates",
            "between_batches": "Pacing requests before the next batch",
            "collecting": "Checking and collecting subtitles",
        }[stage]
        self.elapsed()
        self.query_one("#collect-summary", Static).update(summary_text(counts))

    def finish(self, result, error, code=None):
        self.timer.pause()
        self.phase = "finished"
        recent = self.mode != Mode.HISTORY
        self.continuation = None
        if error:
            title = "Could not finish collection."
            details = error
        else:
            reason = result["stop_reason"]
            if reason == "cancelled":
                title = "Collection canceled."
            elif reason in (
                Code.RATE_LIMITED,
                Code.BOT_CHECK,
                Code.ACCESS_DENIED,
                Code.LOGIN_REQUIRED,
                Code.UNAVAILABLE,
            ):
                title = "Collection blocked."
            elif reason in ("time_budget", "work_budget"):
                title = (
                    "Collection paused; recent candidates remain."
                    if result["recent_deferred"]
                    else "Collection reached its operation limit."
                )
            elif reason:
                title = "Collection stopped."
            elif not recent:
                title = "History verification pass finished."
            elif result["scan_errors"]:
                title = "Bounded scan finished with listing errors."
            else:
                title = "Bounded scan completed."
            details = summary_text(result)
            if recent:
                details += "\n\nThis bounded scan does not establish complete historical coverage."
                if not reason and not result["completed"]:
                    details = (
                        "No new subtitles collected in this bounded scan.\n\n" + details
                    )
            if reason:
                details = describe_reason(reason) + "\n\n" + details
            if (
                reason in ("time_budget", "work_budget", "cancelled")
                and result["recent_deferred"]
            ):
                self.continuation = result["recent_scopes"]
                details += "\n\nChoose Continue recent to check saved recent candidates without re-listing."
        self.query_one("#collect-stage", Static).update(title)
        self.query_one("#collect-summary", Static).update(
            details
            + "\n\nOpen the Library to view saved transcripts, or return to subscriptions."
        )
        self.setup_needed = (code or (result or {}).get("stop_reason")) in (
            Code.TOOL_MISSING,
            Code.TOOL_OUTDATED,
        )
        self.update_actions()
        next_action = (
            "setup"
            if self.setup_needed
            else "continue"
            if self.continuation
            else "library"
            if result and result["completed"]
            else "back"
        )
        self.query_one(f"#collect-{next_action}", Button).focus()

    @on(Button.Pressed, "#collect-continue")
    def continue_recent(self):
        if self.phase != "finished" or not self.continuation:
            return
        self.expected_scopes, self.continuation = self.continuation, None
        self.mode = Mode.CONTINUE
        self.phase = "confirmation"
        self.cancel = threading.Event()
        self.query_one("#collect-title", Label).update(OPERATION_LABELS[self.mode])
        self.query_one("#collect-stage", Static).update("")
        self.query_one("#collect-summary", Static).update("")
        scope = self.query_one("#collect-scope", Static)
        scope.update(self.scope_text())
        scope.display = True
        self.update_actions()
        self.query_one("#collect-back", Button).focus()

    @on(Button.Pressed, "#collect-cancel")
    def stop(self):
        if self.phase == "running":
            self.phase = "canceling"
            self.cancel.set()
            self.update_actions()
            self.elapsed()

    def check_action(self, action, parameters):
        if action == "back" and self.busy:
            return False
        return super().check_action(action, parameters)

    @on(Button.Pressed, "#collect-back")
    def action_back(self):
        if not self.busy:
            self.dismiss(False)

    @on(Button.Pressed, "#collect-setup")
    def open_setup(self):
        self.app.push_screen(YouTubeSetupScreen())

    @on(Button.Pressed, "#collect-library")
    def open_library(self):
        if self.phase == "finished":
            self.dismiss(True)


class SubscriptionsScreen(Screen[bool]):
    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    SubscriptionsScreen > Vertical { padding: 0 2; }
    SubscriptionsScreen DataTable { height: 1fr; }
    SubscriptionsScreen Horizontal { height: auto; }
    SubscriptionsScreen Button { width: auto; min-width: 0; margin-right: 1; }
    SubscriptionsScreen #scan-scope { width: 1fr; }
    """

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.rows = []

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            yield Label("YouTube subscriptions", classes="title")
            yield Static("Scan and collect authorized subtitles. Analysis is separate.")
            yield DataTable(id="subscriptions-table", cursor_type="row")
            yield Static("", id="subscriptions-status", markup=False)
            with Horizontal():
                yield Button("Add channel", id="subscriptions-add")
                yield Button("Edit", id="subscriptions-edit")
                yield Button("Remove", id="subscriptions-remove")
                yield Button("Library", id="subscriptions-library")
                yield Button("Back", id="subscriptions-back")
            with Horizontal():
                yield Select(
                    [("All enabled channels", "all"), ("Selected channel", "one")],
                    value="all",
                    allow_blank=False,
                    id="scan-scope",
                )
                yield Button(
                    "Scan & Collect", id="subscriptions-scan", variant="primary"
                )
                yield Button("Verify more history", id="subscriptions-history")
        yield Footer()

    def on_mount(self):
        self.query_one(DataTable).add_columns(
            "Channel", "State", "Last complete listing", "Lookback", "Subtitles"
        )
        self.refresh_rows()

    def message(self, text):
        self.query_one("#subscriptions-status", Static).update(text)

    def refresh_rows(self):
        selected = self.selected()
        table = self.query_one(DataTable)
        table.clear()
        try:
            self.rows = services.list_subscriptions(self.workspace)
        except Failure as exc:
            self.rows = []
            self.message(str(exc))
        else:
            for i, row in enumerate(self.rows):
                prefs = row["preferences"]
                table.add_row(
                    Text(channel_label(row)),
                    "Enabled" if row["enabled"] else "Paused",
                    row["checkpoint"] or "Not established",
                    f"{prefs['lookback_days']} days",
                    prefs["language"] or "Original",
                )
                if selected and row["url"] == selected["url"]:
                    table.move_cursor(row=i)
            self.message(
                ""
                if self.rows
                else "No subscriptions yet. Add a channel to get started."
            )
        self.update_actions()

    def selected(self):
        index = self.query_one(DataTable).cursor_row
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def scope_rows(self):
        if self.query_one("#scan-scope", Select).value == "one":
            row = self.selected()
            return [row] if row else []
        return [row for row in self.rows if row["enabled"]]

    @on(DataTable.RowHighlighted)
    @on(Select.Changed, "#scan-scope")
    def update_actions(self):
        for action in ("edit", "remove"):
            self.query_one(f"#subscriptions-{action}", Button).disabled = (
                self.selected() is None
            )
        for action in ("scan", "history"):
            self.query_one(
                f"#subscriptions-{action}", Button
            ).disabled = not self.scope_rows()

    @on(Button.Pressed, "#subscriptions-add")
    def add(self):
        self.app.push_screen(SubscriptionForm(self.workspace), self.after_edit)

    @on(Button.Pressed, "#subscriptions-edit")
    def edit(self):
        if row := self.selected():
            self.app.push_screen(SubscriptionForm(self.workspace, row), self.after_edit)

    def after_edit(self, saved):
        if saved:
            self.refresh_rows()
            self.message("Subscription saved. Choose Scan & Collect when ready.")

    @on(Button.Pressed, "#subscriptions-remove")
    def ask_remove(self):
        if row := self.selected():
            self.app.push_screen(
                RemoveSubscription(channel_label(row)),
                lambda ok: self.after_remove(ok, row["url"]),
            )

    def after_remove(self, confirmed, url):
        if not confirmed:
            return
        try:
            services.remove_subscription(self.workspace, url)
        except Failure as exc:
            self.message(str(exc))
        else:
            self.refresh_rows()
            self.message(
                "Subscription removed. Library transcripts and notes were kept."
            )

    @on(Button.Pressed, "#subscriptions-scan")
    def scan(self):
        self.open_collection(Mode.SCAN)

    @on(Button.Pressed, "#subscriptions-history")
    def history(self):
        self.open_collection(Mode.HISTORY)

    def open_collection(self, mode):
        rows = self.scope_rows()
        if rows:
            url = (
                rows[0]["url"]
                if self.query_one("#scan-scope", Select).value == "one"
                else None
            )
            self.app.push_screen(
                CollectionScreen(self.workspace, rows, url, mode), self.after_collect
            )

    def after_collect(self, open_library):
        if open_library:
            self.dismiss(True)
        else:
            self.refresh_rows()

    @on(Button.Pressed, "#subscriptions-library")
    def open_library(self):
        self.dismiss(True)

    @on(Button.Pressed, "#subscriptions-back")
    def action_back(self):
        self.dismiss(False)
