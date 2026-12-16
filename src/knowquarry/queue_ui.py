"""A view of the existing offline weekly queue. This screen does not run jobs."""

import asyncio
from datetime import UTC, datetime
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label, Static

from . import services
from .archive import Failure

STATES = {
    "queued": "Queued",
    "running": "Running (recorded)",
    "retry_pending": "Waiting to retry",
    "partial": "Partial note",
    "completed": "Complete",
    "failed": "Failed",
}
REASONS = {
    "timeout": "The offline preview exceeded its time limit.",
    "runtime_failed": "The offline preview could not finish.",
    "oversized_input": "This transcript exceeds the analysis input limit. It was not truncated.",
    "invalid_or_unavailable_input": "The archived transcript is invalid or could not be read.",
}


def state_label(job):
    if job.state == "queued" and job.published_on is None:
        return "Waiting for date"
    return STATES.get(job.state, "Unknown")


def details(job):
    if job is None:
        return "Select a job to see its attempts and outcome."
    lines = [
        f"{state_label(job)} · Attempts: {job.attempts} · Publication date: {job.published_on or 'unknown'}"
    ]
    if job.error:
        lines.append(
            REASONS.get(
                job.error, "The offline job failed; no further reason was recorded."
            )
        )
    if job.state == "running":
        lines.append(
            "This saved state can remain after an interruption. The weekly command handles recovery."
        )
    if job.retry_after is not None:
        at = datetime.fromtimestamp(job.retry_after, UTC).strftime("%Y-%m-%d %H:%M UTC")
        lines.append(f"Eligible for the next weekly run after {at}.")
    if job.note_missing:
        lines.append("The archived note is missing or unavailable.")
    return "\n".join(lines)


class QueueScreen(Screen):
    BINDINGS: ClassVar = [
        Binding("escape", "back", "Back"),
        Binding("r", "refresh_queue", "Refresh"),
    ]
    DEFAULT_CSS = """
    QueueScreen > Vertical { padding: 0 2; }
    QueueScreen DataTable { height: 1fr; }
    QueueScreen #queue-details { height: auto; margin: 1 0 0 0; }
    QueueScreen #queue-message { height: auto; }
    """

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.jobs = None
        self.loading = False
        self.requeueing = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            yield Label("Weekly Queue", classes="title")
            yield Static(
                "Offline jobs only. Requeue resets all failed or waiting profiles for the selected source. It does not start a run."
            )
            yield Static("Reading the weekly queue…", id="queue-summary", markup=False)
            yield DataTable(id="queue-jobs", cursor_type="row")
            yield Static("", id="queue-details", markup=False)
            yield Static("", id="queue-message", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Back", id="queue-back")
                yield Button("Refresh", id="queue-refresh")
                yield Button("Open note", id="queue-open", disabled=True)
                yield Button("Requeue source", id="queue-retry", disabled=True)
        yield Footer()

    def on_mount(self):
        self.query_one("#queue-jobs", DataTable).add_columns(
            "Title", "Profile", "Status"
        )
        self.action_refresh_queue()
        self.set_interval(3, self.action_refresh_queue)

    def selected(self):
        row = self.query_one("#queue-jobs", DataTable).cursor_row
        return self.jobs[row] if self.jobs and 0 <= row < len(self.jobs) else None

    @on(DataTable.RowHighlighted, "#queue-jobs")
    def update_selection(self):
        job = self.selected()
        self.query_one("#queue-details", Static).update(details(job))
        self.query_one("#queue-open", Button).disabled = not (job and job.note)
        self.query_one("#queue-retry", Button).disabled = self.loading or not (
            job and job.can_requeue
        )

    def show_jobs(self, jobs):
        if jobs != self.jobs:
            selected = self.selected()
            self.jobs = jobs
            table = self.query_one("#queue-jobs", DataTable)
            table.clear()
            for index, job in enumerate(jobs):
                table.add_row(
                    Text(" ".join(job.title.split())),
                    Text(job.profile),
                    state_label(job),
                )
                if selected is not None and job.key == selected.key:
                    table.move_cursor(row=index)
        self.query_one("#queue-summary", Static).update(
            f"{len(jobs)} job{'s' if len(jobs) != 1 else ''} in this workspace."
            if jobs
            else "No queued jobs. Use `knowquarry discover` to load a local catalog."
        )

    def message(self, text):
        self.query_one("#queue-message", Static).update(text)

    @on(Button.Pressed, "#queue-back")
    def action_back(self):
        if not self.requeueing:
            self.dismiss()

    @on(Button.Pressed, "#queue-refresh")
    def action_refresh_queue(self):
        if not self.loading:
            self.loading = True
            self.update_selection()
            self.load_jobs()

    @on(Button.Pressed, "#queue-retry")
    def requeue(self):
        job = self.selected()
        if not self.loading and job and job.can_requeue:
            self.loading = self.requeueing = True
            self.update_selection()
            self.load_jobs(job.source_id)

    @work
    async def load_jobs(self, source_id=None):
        try:
            if source_id is not None:
                count = await asyncio.to_thread(
                    services.requeue_source, self.workspace, source_id
                )
                self.message(
                    f"Requeued {count} offline job{'s' if count != 1 else ''}. Run `knowquarry run` to process the queue."
                    if count
                    else "No jobs for this source still need requeueing."
                )
            jobs = await asyncio.to_thread(services.queue_jobs, self.workspace)
        except Failure as exc:
            if source_id is not None:
                self.message(str(exc))
            else:
                self.query_one("#queue-summary", Static).update(
                    f"Queue refresh failed: {exc}"
                )
        except (OSError, ValueError, RuntimeError):
            self.query_one("#queue-summary", Static).update(
                "Could not access the weekly queue."
            )
        else:
            self.show_jobs(jobs)
        finally:
            self.loading = self.requeueing = False
        self.update_selection()

    @on(Button.Pressed, "#queue-open")
    def open_note(self):
        job = self.selected()
        if job is None or job.note is None:
            return
        try:
            services.open_note(self.workspace, job.note)
        except Failure as exc:
            self.message(f"{exc}\n{job.note}")
        except (OSError, RuntimeError):
            self.message(f"Could not launch the system file opener.\n{job.note}")
        else:
            self.message(f"Requested the system file opener for:\n{job.note}")
