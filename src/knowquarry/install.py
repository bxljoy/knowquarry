"""Install an optional external tool once, after the user has confirmed the exact command.

Only yt-dlp is offered, only through the user's own uv, and only when yt-dlp is not on
PATH already. KnowQuarry never installs silently, upgrades, uses sudo, or changes PATH or
shell configuration. Success means detection passes afterwards, not just exit status 0.
"""

import os
import selectors
import shlex
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from . import youtube

YTDLP_PACKAGE = "yt-dlp[default]"
MANUAL = (
    "Install yt-dlp yourself with one of:\n"
    "  uv tool install 'yt-dlp[default]'   (recommended)\n"
    "  pipx install 'yt-dlp[default]'\n"
    "  brew install yt-dlp\n"
    "or download an official executable from https://github.com/yt-dlp/yt-dlp#installation.\n"
    "Upgrade it the same way later (for example `uv tool upgrade yt-dlp`).\n"
    "YouTube support also needs deno 2.3+ or Node.js 22+; KnowQuarry uses either if present."
)
TIMEOUT = 900
POLL = 0.2
LINE_LIMIT = 500


@dataclass(frozen=True)
class Plan:
    tool: str
    argv: tuple

    @property
    def command(self):
        """The exact command shown for confirmation, shell-quoted."""
        return shlex.join(self.argv)


@dataclass(frozen=True)
class Outcome:
    ok: bool
    message: str
    tooling: youtube.Tooling | None = None


def ytdlp_plan(tooling=None):
    """The install command, or None when it isn't offered.

    Offered only when yt-dlp is missing from PATH and uv is available. An existing
    yt-dlp is never replaced, even an outdated one: upgrading stays the user's step.
    """
    tooling = tooling or youtube.detect()
    if tooling.installed:
        return None
    uv = shutil.which("uv")
    if uv is None:
        return None
    return Plan("yt-dlp", (os.path.abspath(uv), "tool", "install", YTDLP_PACKAGE))


def run(plan, on_line, cancel=None, timeout=TIMEOUT):
    """Run a confirmed plan, streaming combined output lines. Returns the exit code.

    Raises Cancelled or TimeoutError after stopping the whole process group.
    """
    try:
        process = subprocess.Popen(
            list(plan.argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError:
        raise Failed(f"Couldn't start {plan.argv[0]}.") from None
    deadline = monotonic() + timeout
    pending = b""
    with process:
        finished = False
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while selector.get_map():
                    if cancel is not None and cancel.is_set():
                        raise Cancelled("Installation canceled.")
                    if monotonic() > deadline:
                        raise TimeoutError("Installation timed out.")
                    for key, _ in selector.select(POLL):
                        chunk = os.read(key.fd, 65_536)
                        if not chunk:
                            selector.unregister(key.fd)
                            continue
                        *lines, pending = (pending + chunk).split(b"\n")
                        for line in lines:
                            on_line(_text(line))
            if pending:
                on_line(_text(pending))
            code = process.wait(timeout=max(0.1, deadline - monotonic()))
            finished = True
            return code
        finally:
            # Stop the whole group before Popen's exit waits for it.
            if not finished and process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def _text(raw):
    text = raw.decode(errors="replace").rstrip("\r")
    text = "".join(c if c.isprintable() else " " for c in text)
    return text[:LINE_LIMIT]


class Cancelled(Exception):
    pass


class Failed(Exception):
    pass


def tool_bin(plan):
    """uv's tool executable directory, for a PATH hint. Never modifies PATH."""
    try:
        result = subprocess.run(
            [plan.argv[0], "tool", "dir", "--bin"],
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = result.stdout.decode(errors="replace").strip()
    return Path(line) if result.returncode == 0 and line.startswith("/") else None


def verify(plan, exit_code, detect=youtube.detect):
    """Report success only if yt-dlp is now found and compatible."""
    tooling = detect()
    if tooling.installed and tooling.accepts_options:
        return Outcome(
            True, f"yt-dlp {tooling.version} is installed and ready.", tooling
        )
    if tooling.installed:
        return Outcome(
            False,
            "yt-dlp was found but doesn't support the options KnowQuarry needs. "
            + youtube.UPGRADE_HINT,
            tooling,
        )
    folder = tool_bin(plan)
    if folder is not None and (folder / "yt-dlp").exists():
        return Outcome(
            False,
            f"uv installed yt-dlp in {folder}, but that folder isn't on your PATH. "
            "KnowQuarry doesn't change PATH. Run `uv tool update-shell` yourself, then "
            "restart the terminal and KnowQuarry.",
            tooling,
        )
    if exit_code != 0:
        return Outcome(
            False,
            f"The installation failed (exit code {exit_code}). See the installation output.",
            tooling,
        )
    return Outcome(False, "yt-dlp still wasn't found after the installation.", tooling)
