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
    "yt-dlp to fetch subtitles only. KnowQuarry can install it with your approval; upgrades stay manual. "
    "Use it only for videos you have permission to acquire and use."
)


def ready(tooling):
    return tooling is not None and tooling.installed and tooling.accepts_options is True


def fully_ready(tooling):
    return bool(
        ready(tooling) and tooling.runtime and tooling.detected_runtimes and tooling.ejs
    )


def setup_label(tooling, plan):
    if tooling is None or fully_ready(tooling):
        return "View dependencies"
    return "Install yt-dlp" if plan is not None else "Fix YouTube setup"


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
    ConfirmInstall > Vertical { width: 90%; max-width: 76; height: 85%; border: round $warning; padding: 0 1; background: $surface; }
    ConfirmInstall VerticalScroll { height: 1fr; }
    ConfirmInstall Button { width: 1fr; min-width: 0; margin-right: 1; }
    """

    def __init__(self, plan):
        super().__init__()
        self.plan = plan

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Install yt-dlp now?", classes="title")
            with VerticalScroll():
                yield Static(
                    f"KnowQuarry will run exactly this command:\n\n  {self.plan.command}\n\n"
                    "It installs yt-dlp and its Python dependencies for your user account via uv, "
                    "using uv's package index (PyPI by default). It doesn't use sudo, change PATH "
                    "or your shell configuration, or install Node.js or deno.",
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
    """One visible phase; the installation log is optional once verification finishes."""

    BINDINGS: ClassVar = [Binding("escape", "close", "Return")]
    DEFAULT_CSS = """
    YouTubeSetupScreen { align: center middle; }
    YouTubeSetupScreen > Vertical { width: 94%; max-width: 92; height: 92%; border: round $accent; padding: 0 1; background: $surface; }
    YouTubeSetupScreen VerticalScroll { height: 1fr; }
    YouTubeSetupScreen Log { height: 8; border: round $panel; }
    YouTubeSetupScreen #yt-result { margin: 1 0; }
    YouTubeSetupScreen .tool-buttons { height: auto; }
    YouTubeSetupScreen Button { width: 1fr; min-width: 0; margin-right: 1; }
    """

    def __init__(self, entry="dashboard", tooling=None, plan=None):
        super().__init__()
        self.entry = entry
        self.tooling = tooling
        self.plan = plan
        self.cancel = None
        self.phase = "idle"
        self.has_log = False

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("YouTube dependencies", classes="title")
            with VerticalScroll():
                yield Static(INTRO, markup=False)
                yield Static("", id="yt-result", markup=False)
                yield Static("", id="yt-status", markup=False)
                yield Log(id="yt-log", max_lines=400)
                yield Static(install.MANUAL, id="yt-manual", markup=False)
            with Horizontal(classes="tool-buttons", id="yt-extras"):
                yield Button("Show details", id="yt-details")
                yield Button("Manual instructions", id="yt-manual-toggle")
            with Horizontal(classes="tool-buttons"):
                yield Button("Install yt-dlp", id="yt-install", variant="primary")
                yield Button("Recheck", id="yt-recheck")
                yield Button("Cancel installation", id="yt-cancel", variant="error")
                yield Button("Return", id="yt-close", variant="primary")

    def on_mount(self):
        self.query_one("#yt-manual").display = False
        self.set_details(False)
        if self.tooling is None:
            self.recheck()
        else:
            self.show_result(self.tooling, self.plan)

    @property
    def busy(self):
        return self.phase in ("checking", "installing", "canceling", "verifying")

    def set_details(self, show):
        self.query_one("#yt-status").display = show
        self.query_one("#yt-log").display = show and self.has_log
        self.query_one("#yt-details", Button).label = (
            "Hide details" if show else "Show details"
        )

    def update_phase(self, phase, message):
        self.phase = phase
        self.query_one("#yt-result", Static).update(message)
        self.query_one("#yt-extras").display = not self.busy
        self.query_one("#yt-install").display = self.plan is not None and not self.busy
        self.query_one("#yt-recheck").display = not self.busy and phase != "ready"
        self.query_one("#yt-cancel").display = phase in ("installing", "canceling")
        self.query_one("#yt-cancel", Button).disabled = phase == "canceling"
        back = self.query_one("#yt-close", Button)
        back.disabled = self.busy
        back.label = {
            "wizard": "Continue setup",
            "dashboard": "Back to dashboard",
            "library": "Continue to video"
            if ready(self.tooling)
            else "Back to Library",
        }[self.entry]
        if phase == "ready":
            self.set_details(False)
            self.query_one("#yt-manual").display = False
            back.focus()

    @on(Button.Pressed, "#yt-recheck")
    def recheck(self):
        if not self.busy:
            self.set_details(False)
            self.update_phase("checking", "Checking YouTube dependencies…")
            self.detect()

    @work(thread=True)
    def detect(self):
        probes = self.app.probes
        tooling = probes.youtube()
        plan = probes.install_plan(tooling)
        self.app.call_from_thread(self.show_result, tooling, plan)

    def show_result(self, tooling, plan, outcome=None):
        self.tooling, self.plan = tooling, plan
        self.query_one("#yt-status", Static).update(describe(tooling))
        if outcome is not None and not outcome.ok:
            self.update_phase("failed", outcome.message)
            self.set_details(True)
        elif fully_ready(tooling):
            self.update_phase(
                "ready",
                f"YouTube support is ready. Verified yt-dlp {tooling.version}, its JavaScript runtime and EJS.",
            )
        elif tooling.installed:
            self.update_phase(
                "failed",
                "yt-dlp is installed, but some YouTube dependencies need attention.",
            )
            self.set_details(True)
        elif plan is None:
            self.update_phase(
                "needs-install",
                "yt-dlp is missing and uv isn't available. Use the manual instructions.",
            )
        else:
            self.update_phase(
                "needs-install",
                "yt-dlp isn't installed. Local files still work without it.",
            )

    @on(Button.Pressed, "#yt-details")
    def toggle_details(self):
        self.set_details(not self.query_one("#yt-status").display)

    @on(Button.Pressed, "#yt-manual-toggle")
    def toggle_manual(self):
        manual = self.query_one("#yt-manual")
        manual.display = not manual.display
        if manual.display:
            manual.scroll_visible()

    @on(Button.Pressed, "#yt-install")
    def ask(self):
        if self.plan is not None and not self.busy:
            self.app.push_screen(ConfirmInstall(self.plan), self.confirmed)

    def confirmed(self, accepted):
        if not accepted:
            self.update_phase("needs-install", "Nothing was installed.")
            return
        self.cancel = threading.Event()
        log = self.query_one("#yt-log", Log)
        log.clear()
        self.has_log = True
        self.query_one("#yt-status").display = False
        self.query_one("#yt-manual").display = False
        log.display = True
        log.write_line(f"$ {self.plan.command}")
        self.update_phase("installing", "Installing yt-dlp…")
        self.run_install(self.plan, self.cancel)

    def verifying(self):
        if self.cancel.is_set():
            return False
        self.update_phase("verifying", "Verifying yt-dlp, JavaScript runtime and EJS…")
        return True

    @work(thread=True)
    def run_install(self, plan, cancel):
        log = self.query_one("#yt-log", Log)

        def on_line(line):
            self.app.call_from_thread(log.write_line, line)

        probes = self.app.probes
        try:
            code = probes.install_run(plan, on_line, cancel)
            on_line(f"[exit code {code}]")
            if not self.app.call_from_thread(self.verifying):
                raise install.Cancelled
            outcome = probes.install_verify(plan, code)
        except install.Cancelled:
            outcome = install.Outcome(
                False,
                "Installation canceled. Some files may already have been written.",
            )
        except TimeoutError:
            outcome = install.Outcome(False, "Installation timed out and was stopped.")
        except (install.Failed, OSError) as exc:
            message = (
                str(exc)
                if isinstance(exc, install.Failed)
                else "Could not complete the installation check."
            )
            outcome = install.Outcome(False, message)
        tooling = outcome.tooling or probes.youtube()
        self.app.call_from_thread(
            self.installed, outcome, tooling, probes.install_plan(tooling)
        )

    def installed(self, outcome, tooling, plan):
        self.cancel = None
        self.show_result(tooling, plan, outcome)

    @on(Button.Pressed, "#yt-cancel")
    def stop(self):
        if self.phase == "installing":
            self.cancel.set()
            self.update_phase("canceling", "Canceling installation…")

    @on(Button.Pressed, "#yt-close")
    def action_close(self):
        if self.phase == "installing":
            self.stop()
        elif not self.busy:
            self.dismiss(self.tooling)
