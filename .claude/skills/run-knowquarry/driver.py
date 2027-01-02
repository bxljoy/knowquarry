# /// script
# requires-python = ">=3.11"
# dependencies = ["pyte==0.8.2", "pillow>=11"]
# ///
"""Drive the real KnowQuarry app in a sandbox: no accounts, no models, no user data.

    uv run --script .claude/skills/run-knowquarry/driver.py tui < commands
    uv run --script .claude/skills/run-knowquarry/driver.py run knowquarry search "waiting"

`tui` starts `.venv/bin/knowquarry` in a pseudo-terminal, reads one command per line from
stdin and stops at the first failure. SKILL.md lists the commands. `run` runs any program
with the same sandbox environment. See SKILL.md for what the sandbox replaces.
"""

import argparse
import codecs
import fcntl
import json
import os
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
VENV = REPO / ".venv" / "bin"
MARKER = ".knowquarry-run-sandbox"
DEFAULT = Path(tempfile.gettempdir()) / "knowquarry-run"

SAMPLES = {
    "The library waiting list": [
        "The library has more readers than available copies.",
        "A waiting list gives each returned copy to the next reader.",
        "The supply of copies stays fixed at first.",
        "The arrival rate determines how quickly demand grows.",
    ],
    "Bread and heat": [
        "Bread rises because yeast releases gas inside the dough.",
        "A hot oven sets the crust before the gas escapes.",
    ],
}


class Fail(Exception):
    pass


# --- sandbox -----------------------------------------------------------------------


def environment(root):
    """Built from nothing, so no real HOME, API key or CLI on PATH can leak in."""
    return {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "home" / ".config"),
        "XDG_DATA_HOME": str(root / "home" / ".local" / "share"),
        "CODEX_HOME": str(root / "home" / ".codex"),
        "TMPDIR": str(root / "tmp"),
        # Fakes first. Not Homebrew or ~/.local/bin, so yt-dlp and uv are "not installed".
        "PATH": os.pathsep.join(
            map(str, [root / "codex", root / "claude", root / "bin", VENV])
        )
        + ":/usr/bin:/bin",
        # Without this, Python opens links on macOS with /usr/bin/osascript, not `open`.
        "BROWSER": "open %s",
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
        "LANG": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def knowquarry(root, *args):
    done = subprocess.run(
        [VENV / "knowquarry", *map(str, args)],
        env=environment(root),
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise Fail(f"knowquarry {args[0]} failed: {done.stderr or done.stdout}")
    return done.stdout


def create(root, engine):
    sys.path.insert(0, str(REPO / "tests"))
    sys.executable = str(VENV / "python")  # The fakes use it as their interpreter.
    from fake_claude import FakeClaude
    from fake_codex import FakeCodex

    for folder in ("home", "tmp", "bin", "shots"):
        (root / folder).mkdir(parents=True)
    (root / MARKER).touch()
    FakeCodex(root / "codex")
    FakeClaude(root / "claude")
    # "Open in editor" and links must not open windows on the real desktop.
    for name in ("open", "xdg-open"):
        shim = root / "bin" / name
        log = shlex.quote(str(root / "opened.log"))
        shim.write_text(f'#!/bin/sh\necho "$0 $*" >> {log}\n')
        shim.chmod(0o700)
    # macOS scans a new executable on its first start, which can take seconds. Do it now,
    # or the app shows "Checking this computer…" for that long.
    for name in ("codex", "claude"):
        subprocess.run(
            [root / name / name, "--version"],
            env=environment(root),
            capture_output=True,
            check=False,
        )
        (root / name / "calls.jsonl").unlink(missing_ok=True)
    if engine == "fresh":
        return
    workspace = root / "home" / "KnowledgeBase" / "KnowQuarry"
    for number, (title, lines) in enumerate(SAMPLES.items()):
        text = root / "home" / f"sample-{number}.txt"
        text.write_text("\n\n".join(lines) + "\n")
        found = json.loads(knowquarry(root, "import", text, "--title", title))
        if number == 0:
            claim = {
                "section": "Walkthrough",
                "kind": "source_claim",
                "refs": ["s0002"],
                "span": ["s0001", "s0004"],
                "text": "Returned copies go to the next reader on a waiting list.",
            }
            note = {"schema_version": 1, "source_id": found["source_id"]}
            path = root / "home" / "note.json"
            path.write_text(json.dumps(note | {"items": [claim]}))
            knowquarry(root, "analyze", found["source_id"], "--candidate", path)
    settings = root / "home" / ".config" / "knowquarry" / "config.toml"
    settings.parent.mkdir(parents=True)
    runtime = "" if engine == "none" else f'runtime = "{engine}"\n'
    settings.write_text(
        # JSON string escapes are valid in TOML.
        f"version = 1\nworkspace = {json.dumps(str(workspace), ensure_ascii=False)}\n\n"
        f"[analysis]\n{runtime}"
    )


def sandbox(root, engine, keep):
    root = root.expanduser().resolve()
    if not (VENV / "knowquarry").exists():
        raise Fail("No .venv. Run: uv sync --locked --python 3.12")
    if (root / MARKER).exists():
        if keep:
            return root
        shutil.rmtree(root)
    elif root.exists() and any(root.iterdir()):
        raise Fail(f"{root} is not a driver sandbox. Choose another --sandbox.")
    create(root, engine)
    return root


# --- terminal ----------------------------------------------------------------------

KEYS = {
    "enter": "\r",
    "escape": "\x1b",
    "tab": "\t",
    "shift+tab": "\x1b[Z",
    "space": " ",
    "backspace": "\x7f",
    "up": "\x1b[A",
    "down": "\x1b[B",
    "right": "\x1b[C",
    "left": "\x1b[D",
    "home": "\x1b[H",
    "end": "\x1b[F",
    "pageup": "\x1b[5~",
    "pagedown": "\x1b[6~",
    "delete": "\x1b[3~",
    "f3": "\x1bOR",
    "shift+f3": "\x1b[1;2R",
}
# Sequences pyte does not know and would print as text.
UNKNOWN = re.compile(
    r"\x1b\[[<>=][0-9;]*[a-zA-Z]|\x1b\[\??[0-9;]*\$p|\x1bP.*?\x1b\\", re.DOTALL
)
PARTIAL = re.compile(r"\x1b(\[[0-9;<>=?$]*|P[^\x1b]*)?$")


class Terminal:
    def __init__(self, root, argv, columns, rows):
        import pyte

        self.root = root
        self.screen = pyte.Screen(columns, rows)
        self.stream = pyte.Stream(self.screen)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.pending = ""
        self.status = None
        self.expected = 0  # The exit code; `exit N` changes it.
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(root / "home")
            os.execve(argv[0], argv, environment(root))  # noqa: S606 - no shell is intended
        self.resize(columns, rows)

    def resize(self, columns, rows):
        size = struct.pack("HHHH", rows, columns, 0, 0)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, size)
        self.screen.resize(rows, columns)

    def pump(self, seconds):
        """Read for up to `seconds`. True if anything arrived."""
        if self.status is not None:
            return False
        if not select.select([self.fd], [], [], seconds)[0]:
            return False
        try:
            data = os.read(self.fd, 65536)
        except OSError:  # Linux reports the closed terminal this way.
            data = b""
        if not data:
            self.status = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
            return False
        text = self.pending + self.decoder.decode(data)
        cut = PARTIAL.search(text)
        self.pending = text[cut.start() :] if cut else ""
        self.stream.feed(UNKNOWN.sub("", text[: cut.start()] if cut else text))
        return True

    def settle(self, quiet=0.25, limit=5):
        end = time.monotonic() + limit
        while time.monotonic() < end and self.pump(quiet):
            pass

    def send(self, text):
        if self.status is not None:
            raise Fail(f"The app has exited with code {self.status}")
        os.write(self.fd, text.encode())

    def text(self):
        return "\n".join(line.rstrip() for line in self.screen.display).rstrip()

    def wait(self, wanted, present=True, limit=15):
        end = time.monotonic() + limit

        def holds():
            text = self.text()  # Empty until the app first draws: nothing is gone yet.
            return bool(text) and (wanted in text) is present

        while True:
            if holds():
                self.settle()
                if holds():  # Still, after any pending redraw.
                    return
            if time.monotonic() > end or self.status is not None:
                state = "not shown" if present else "still shown"
                raise Fail(f"{wanted!r} is {state} after {limit} s")
            self.pump(0.1)

    def key(self, name):
        if name in KEYS:
            self.send(KEYS[name])
        elif re.fullmatch(r"ctrl\+[a-z]", name):
            self.send(chr(ord(name[-1]) - 96))
        elif len(name) == 1:
            self.send(name)
        else:
            raise Fail(f"Unknown key {name!r}")
        self.settle()

    def click(self, wanted, number=1):
        # Not `display`: a wide character takes two columns but one string position.
        for y in range(self.screen.lines):
            cells = [self.screen.buffer[y][x].data for x in range(self.screen.columns)]
            starts = [x for x, cell in enumerate(cells) for _ in cell]
            for match in re.finditer(re.escape(wanted), "".join(cells)):
                number -= 1
                if number == 0:
                    x = starts[(match.start() + match.end() - 1) // 2] + 1
                    for kind in "Mm":  # Press, release.
                        self.send(f"\x1b[<0;{x};{y + 1}{kind}")
                    self.settle()
                    return
        raise Fail(f"{wanted!r} is not on the screen to click")

    def shot(self, name):
        path = self.root / "shots" / f"{name}.png"
        draw(self.screen, path)
        return path

    def close(self):
        if self.status is None:
            try:
                os.kill(self.pid, signal.SIGTERM)
                end = time.monotonic() + 3
                while self.status is None and time.monotonic() < end:
                    self.pump(0.1)
                if self.status is None:
                    os.kill(self.pid, signal.SIGKILL)
                    os.waitpid(self.pid, 0)
            except ProcessLookupError:
                pass
        stop_engines(self.root)


def stop_engines(root):
    """End fake engines the app left behind: each runs in a session of its own."""
    try:
        listed = subprocess.run(
            ["ps", "-axww", "-o", "pid=,command="],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
    except FileNotFoundError:  # A minimal container. The slow fake ends by itself.
        return
    engines = [f"{root / name / name} " for name in ("codex", "claude")]
    for line in listed.splitlines():
        pid, _, command = line.strip().partition(" ")
        if any(engine in f"{command} " for engine in engines):
            try:
                os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError:
                pass


def draw(screen, path):
    from PIL import Image, ImageColor, ImageDraw, ImageFont

    for name in (
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ):
        if Path(name).exists():
            font = ImageFont.truetype(name, 15)
            break
    else:
        raise Fail("No monospace font. On Ubuntu: apt-get install fonts-dejavu-core")
    wide, high = 9, 19

    def colour(value, default):
        if value == "default":
            return default
        value = {"brown": "#aa8800"}.get(value, value)
        if re.fullmatch(r"[0-9a-f]{6}", value):
            return f"#{value}"
        try:
            ImageColor.getrgb(value)
        except ValueError:  # pyte names such as "brightblack".
            return default
        return value

    image = Image.new("RGB", (screen.columns * wide, screen.lines * high), "#121212")
    pen = ImageDraw.Draw(image)
    for y in range(screen.lines):
        for x in range(screen.columns):
            cell = screen.buffer[y][x]
            fore, back = colour(cell.fg, "#e0e0e0"), colour(cell.bg, "#121212")
            if cell.reverse:
                fore, back = back, fore
            left, top = x * wide, y * high
            if cell.data:
                pen.rectangle((left, top, left + wide - 1, top + high - 1), fill=back)
            if cell.data.strip():
                pen.text((left, top), cell.data, font=font, fill=fore)
            if cell.underscore:
                pen.line((left, top + high - 2, left + wide, top + high - 2), fill=fore)
    image.save(path)


# --- commands ----------------------------------------------------------------------


def perform(terminal, line):
    verb, _, rest = line.partition(" ")
    rest = rest.strip()
    if verb == "key":
        for name in rest.split():
            terminal.key(name)
    elif verb == "type":
        terminal.send(rest)
        terminal.settle()
    elif verb == "click":
        number = re.match(r"#(\d+) ", rest)
        terminal.click(rest[number.end() :], int(number[1])) if number else (
            terminal.click(rest)
        )
    elif verb == "wait":
        terminal.wait(rest)
    elif verb == "gone":
        terminal.wait(rest, present=False)
    elif verb == "screen":
        print(terminal.text(), flush=True)
    elif verb == "shot":
        if not re.fullmatch(r"[\w-]+", rest):
            raise Fail("Name a shot with letters, digits, - and _")
        print(terminal.shot(rest), flush=True)
    elif verb == "resize":
        columns, rows = map(int, rest.split("x"))
        terminal.resize(columns, rows)
        terminal.settle()
    elif verb == "sleep":
        end = time.monotonic() + float(rest)
        while (left := end - time.monotonic()) > 0 and terminal.status is None:
            terminal.pump(left)
    elif verb == "exit":  # Assert that the app ended, and how.
        end = time.monotonic() + 10
        while terminal.status is None and time.monotonic() < end:
            terminal.pump(0.1)
        if terminal.status != int(rest or 0):
            raise Fail(f"Exit code is {terminal.status}, expected {rest or 0}")
        terminal.expected = terminal.status
    else:
        raise Fail(f"Unknown command {verb!r}")


def tui(root, args):
    columns, rows = map(int, args.size.split("x"))
    argv = [str(VENV / "knowquarry"), *args.arguments]
    terminal = Terminal(root, argv, columns, rows)
    try:
        for line in sys.stdin:
            line = line.strip()
            if line and not line.startswith("#"):
                try:
                    perform(terminal, line)
                except (Fail, ValueError) as error:
                    print(f"FAILED: {line}\n{error}\n--- screen", file=sys.stderr)
                    print(terminal.text(), file=sys.stderr)
                    return 1
        terminal.settle()
        if terminal.status not in (None, terminal.expected):
            print(
                f"FAILED: the app exited with code {terminal.status}", file=sys.stderr
            )
            print(terminal.text(), file=sys.stderr)
            return 1
    finally:
        terminal.close()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sandbox", type=Path, default=DEFAULT)
    parser.add_argument("--keep", action="store_true", help="reuse the last sandbox")
    parser.add_argument(
        "--engine",
        choices=("codex", "claude-plan", "none", "fresh"),
        default="codex",
        help="the fake engine in Settings; fresh: nothing set up, opens the wizard",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("tui", help="drive the app with commands from stdin")
    command.add_argument("--size", default="110x36")
    command.add_argument("arguments", nargs="*", help="arguments for knowquarry")
    command = commands.add_parser("run", help="run a program in the sandbox")
    command.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        root = sandbox(args.sandbox, args.engine, args.keep)
    except Fail as error:
        sys.exit(str(error))
    print(f"sandbox: {root}", file=sys.stderr)
    for name in ("yt-dlp", "uv"):
        if found := shutil.which(name, path=environment(root)["PATH"]):
            print(f"warning: the real {found} is reachable", file=sys.stderr)
    if args.command == "tui":
        return tui(root, args)
    env = environment(root)
    program = shutil.which(args.argv[0], path=env["PATH"]) if args.argv else None
    if program is None:
        sys.exit("Nothing to run, or not on the sandbox PATH")
    return subprocess.run(
        [program, *args.argv[1:]], env=env, cwd=root / "home", check=False
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
