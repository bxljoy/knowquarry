"""One YouTube dependency dialog, shared by the wizard, Settings, dashboard and Library."""

import threading
from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Log, Static

from . import install, youtube

ICONS = {"ok": "✓", "warning": "!", "missing": "✗", "info": "·"}
INTRO = (
    "YouTube support is optional: local transcript files work without it. It uses "
    "yt-dlp, a separate tool you install and upgrade yourself, to fetch subtitles only. "
    "Use it only for videos you have permission to acquire and use."
)


def ready(tooling):
    return tooling is not None and tooling.installed and tooling.accepts_options is True


def describe(tooling):
    lines = []
    for name, status, detail, hint in youtube.checks(tooling):
        lines.append(f"{ICONS[status]} {name}: {detail}")
        if hint and status != "ok":
            lines.append(f"    {hint}")
    return "\n".join(lines)


class ConfirmInstall(ModalScreen[bool]):
    """Show the exact command. Nothing runs without an explicit yes."""

    BINDINGS: ClassVar = [Binding("escape", "decline", "Cancel")]
    DEFAULT_CSS = """
    ConfirmInstall { align: center middle; }
    ConfirmInstall > Vertical { width: 90%; max-width: 90; height: auto; border: round $warning; padding: 0 1; background: $surface; }
    """

    def __init__(self, plan):
        super().__init__()
        self.plan = plan

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Install yt-dlp now?", classes="title")
            yield Static(
                f"KnowQuarry will run exactly this command:\n\n  {self.plan.command}\n\n"
                "It installs yt-dlp for your user account in uv's own tool folder, "
                "downloading it from the Python Package Index. It doesn't use sudo, change "
                "PATH or your shell configuration, or install Node.js, deno or anything else.",
                id="install-command",
                markup=False,
            )
            with Horizontal(classes="buttons"):
                yield Button("Don't install", id="install-decline")
                yield Button("Run this command", id="install-accept", variant="warning")

    def on_mount(self):
        self.query_one("#install-decline", Button).focus()

    @on(Button.Pressed, "#install-decline")
    def action_decline(self):
        self.dismiss(False)

    @on(Button.Pressed, "#install-accept")
    def accept(self):
        self.dismiss(True)


class YouTubeSetupScreen(ModalScreen[youtube.Tooling | None]):
    """Check yt-dlp, its JavaScript runtime and EJS; offer a confirmed install if missing.

    Dismisses with the latest detection result, or None if it never completed.
    """

    BINDINGS: ClassVar = [Binding("escape", "close", "Close")]
    DEFAULT_CSS = """
    YouTubeSetupScreen { align: center middle; }
    YouTubeSetupScreen > Vertical { width: 90%; max-width: 100; height: 90%; border: round $accent; padding: 0 1; background: $surface; }
    YouTubeSetupScreen VerticalScroll { height: 1fr; }
    YouTubeSetupScreen Log { height: 10; border: round $panel; }
    YouTubeSetupScreen #yt-result { margin: 1 0 0 0; }
    """

    def __init__(self):
        super().__init__()
        self.tooling = None
        self.plan = None
        self.cancel = None
        self.message = None  # An outcome to show once, instead of the status note.

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("YouTube support: yt-dlp", classes="title")
            with VerticalScroll():
                yield Static(INTRO, markup=False)
                yield Static("Checking yt-dlp…", id="yt-status", markup=False)
                yield Static(install.MANUAL, id="yt-manual", markup=False)
                yield Log(id="yt-log", max_lines=400)
                yield Static("", id="yt-result", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Install yt-dlp now", id="yt-install", variant="primary")
                yield Button("Manual instructions", id="yt-manual-toggle")
                yield Button("Check again", id="yt-recheck")
                yield Button("Cancel installation", id="yt-cancel", variant="error")
                yield Button("Close", id="yt-close")

    def on_mount(self):
        for selector in ("#yt-manual", "#yt-log", "#yt-install", "#yt-cancel"):
            self.query_one(selector).display = False
        self.recheck()

    @property
    def busy(self):
        return self.cancel is not None

    @on(Button.Pressed, "#yt-recheck")
    @work(thread=True, exclusive=True, group="yt-detect")
    def recheck(self):
        self.app.call_from_thread(
            self.query_one("#yt-status", Static).update, "Checking yt-dlp…"
        )
        tooling = self.app.probes.youtube()
        plan = self.app.probes.install_plan(tooling)
        self.app.call_from_thread(self.show, tooling, plan)

    def show(self, tooling, plan):
        self.tooling, self.plan = tooling, plan
        self.query_one("#yt-status", Static).update(describe(tooling))
        self.query_one("#yt-install").display = plan is not None and not self.busy
        if ready(tooling):
            note = "YouTube support is ready."
        elif tooling.installed:
            note = "Upgrade yt-dlp yourself; KnowQuarry doesn't replace or upgrade it."
        elif plan is None:
            note = "uv isn't available, so KnowQuarry can't offer to install yt-dlp. Use the manual instructions."
        else:
            note = "Install yt-dlp now, follow the manual instructions, or close to skip for now."
        if not self.busy:
            self.query_one("#yt-result", Static).update(self.message or note)
            self.message = None

    @on(Button.Pressed, "#yt-manual-toggle")
    def toggle_manual(self):
        manual = self.query_one("#yt-manual")
        manual.display = not manual.display

    @on(Button.Pressed, "#yt-install")
    def ask(self):
        if self.plan is not None and not self.busy:
            self.app.push_screen(ConfirmInstall(self.plan), self.confirmed)

    def confirmed(self, accepted):
        if not accepted:
            self.message = "Nothing was installed."
            self.show(self.tooling, self.plan)
            return
        self.cancel = threading.Event()
        log = self.query_one("#yt-log", Log)
        log.clear()
        log.display = True
        log.write_line(f"$ {self.plan.command}")
        for selector, busy_display in (("#yt-install", False), ("#yt-cancel", True)):
            self.query_one(selector).display = busy_display
        for selector in ("#yt-recheck", "#yt-close"):
            self.query_one(selector).disabled = True
        self.query_one("#yt-result", Static).update(
            "Installing… this can take a minute."
        )
        self.run_install(self.plan, self.cancel)

    @work(thread=True)
    def run_install(self, plan, cancel):
        log = self.query_one("#yt-log", Log)

        def on_line(line):
            self.app.call_from_thread(log.write_line, line)

        probes = self.app.probes
        try:
            code = probes.install_run(plan, on_line, cancel)
        except install.Cancelled:
            outcome = install.Outcome(
                False, "Installation canceled. Check again to see what's present."
            )
        except TimeoutError:
            outcome = install.Outcome(False, "Installation timed out and was stopped.")
        except install.Failed as exc:
            outcome = install.Outcome(False, str(exc))
        else:
            on_line(f"[exit code {code}] Verifying…")
            outcome = probes.install_verify(plan, code)
        tooling = outcome.tooling or probes.youtube()
        self.app.call_from_thread(self.installed, outcome, tooling)

    def installed(self, outcome, tooling):
        self.cancel = None
        self.query_one("#yt-cancel").display = False
        for selector in ("#yt-recheck", "#yt-close"):
            self.query_one(selector).disabled = False
        self.message = outcome.message
        self.show(tooling, self.app.probes.install_plan(tooling))

    @on(Button.Pressed, "#yt-cancel")
    def stop(self):
        if self.busy:
            self.cancel.set()
            self.query_one("#yt-result", Static).update("Canceling…")

    @on(Button.Pressed, "#yt-close")
    def action_close(self):
        if self.busy:
            self.stop()
            return
        self.dismiss(self.tooling)
