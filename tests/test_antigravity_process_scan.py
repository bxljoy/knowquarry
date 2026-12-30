"""How the Stage 0A and 0B tools find `agy` processes that were left behind.

Both tools have their own copy of the scan, so each test runs for both.
"""

import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

EVALS = Path(__file__).resolve().parents[1] / "evals" / "antigravity"
MARKER = "knowquarry-scan-test-marker"
MAC = pytest.mark.skipif(sys.platform != "darwin", reason="macOS process scan")


def load(name):
    spec = importlib.util.spec_from_file_location(f"scan_{name}", EVALS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # Its dataclasses need this.
    spec.loader.exec_module(module)
    return module


TOOLS = {name: load(name) for name in ("stage0a_diagnostics", "stage0_harness")}


@pytest.fixture(params=TOOLS)
def tool(request):
    return TOOLS[request.param]


@pytest.fixture
def detached():
    """Start a process that isn't a descendant of this one, with a large environment."""
    started = []

    def start(size):
        code = (
            "import subprocess, sys\n"
            "quiet = dict.fromkeys(('stdin', 'stdout', 'stderr'), subprocess.DEVNULL)\n"
            "argv = [sys.executable, '-c', 'import time; time.sleep(60)']\n"
            "print(subprocess.Popen(argv, start_new_session=True, **quiet).pid)"
        )
        env = {"PATH": os.environ["PATH"], "MARK": MARKER}
        # One variable has a limit of 128 KB on Linux, so use several.
        env |= {f"PAD{n}": "x" * 90_000 for n in range(size // 90_000)}
        found = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, check=True
        )
        started.append(int(found.stdout))
        return started[-1]

    yield start
    for pid in started:
        os.kill(pid, signal.SIGKILL)


@MAC
@pytest.mark.parametrize("size", [0, 270_000, 630_000])
def test_the_second_scan_finds_a_detached_process(tool, detached, size):
    pid = detached(size)
    deadline = time.monotonic() + 20
    found = []
    while not found and time.monotonic() < deadline:
        scan = tool._scan_processes_macos_libproc(os.getpid(), (MARKER,))
        found = [one for one in scan if one["pid"] == pid]
    assert found and found[0]["reason"] == "detached_marker_match"
    assert found[0]["comm"].lower().startswith("python")


@MAC
def test_the_second_snapshot_agrees_with_ps(monkeypatch, detached):
    tool = TOOLS["stage0a_diagnostics"]
    pid = detached(0)
    first = tool._snapshot_uid_processes()

    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(tool.subprocess, "run", slow)
    second = tool._snapshot_uid_processes()
    for one in (pid, os.getpid()):
        for fact in ("ppid", "pgid"):
            assert second[one][fact] == first[one][fact]
    assert second[pid]["comm"].startswith("/")  # A full path, as `ps` gives it.


class Library:
    """A fake libSystem with these processes, all children of process 1."""

    def __init__(self, pids, unreadable=(), growing=0):
        self.pids, self.unreadable, self.growing = pids, unreadable, growing

    def proc_listallpids(self, buffer, size):
        if buffer is None:
            return 1
        room = len(buffer)
        if self.growing:  # There are more processes than fit.
            self.growing -= 1
            return room
        buffer[: len(self.pids)] = self.pids
        return len(self.pids)

    def proc_pidinfo(self, pid, _flavor, _arg, info, _size):
        if pid in self.unreadable:
            return 0
        raw = bytearray(136)
        raw[16:20] = (1).to_bytes(4, sys.byteorder)
        raw[20:24] = os.getuid().to_bytes(4, sys.byteorder)
        info.raw = bytes(raw)
        return 136

    def proc_pidpath(self, *_):
        return 0

    def sysctl(self, *_):
        return -1


@pytest.fixture
def use(monkeypatch):
    def replace(tool, library):
        monkeypatch.setattr(tool.sys, "platform", "darwin")
        monkeypatch.setattr(tool.ctypes, "CDLL", lambda _path: library)

    return replace


def scans(tool):
    """Every function that relies on libproc, for this tool."""
    yield lambda: tool._scan_processes_macos_libproc(os.getpid(), (MARKER,))
    if hasattr(tool, "_snapshot_uid_processes"):
        yield tool._snapshot_uid_processes


def no_ps(tool, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(tool.subprocess, "run", fail)


@pytest.mark.parametrize(
    "library, words",
    [
        (Library([]), "could not be listed"),
        (Library([os.getpid(), 5], growing=9), "stayed incomplete"),
        (Library([os.getpid(), 5], unreadable=(os.getpid(), 5)), "could not be read"),
    ],
)
def test_a_broken_list_is_never_taken_for_an_empty_one(
    tool, monkeypatch, use, library, words
):
    no_ps(tool, monkeypatch)
    use(tool, library)
    for scan in scans(tool):
        if library.growing:
            library.growing = 9
        with pytest.raises(RuntimeError, match=words):
            scan()


def test_a_list_that_was_cut_off_is_read_again(tool, use):
    library = Library([os.getpid(), 5], growing=2)
    use(tool, library)
    assert tool._libproc_pids(library) == [os.getpid(), 5]


def test_other_systems_need_ps(tool, monkeypatch):
    no_ps(tool, monkeypatch)
    monkeypatch.setattr(tool.sys, "platform", "freebsd14")
    with pytest.raises(RuntimeError):
        tool.default_process_inspector("tag")
    if hasattr(tool, "_snapshot_uid_processes"):
        with pytest.raises(RuntimeError, match="could not be listed"):
            tool._snapshot_uid_processes()


def test_ps_output_may_hold_bytes_that_are_no_text(tool, monkeypatch, tmp_path):
    """A name or an environment can hold any bytes."""
    ps = tmp_path / "ps"
    ps.write_text(f"#!/bin/sh\nprintf '77 1 77 caf\\351 {MARKER}\\n'\n")
    ps.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(tool.sys, "platform", "darwin")
    found = tool._scan_processes_macos_ps(os.getpid(), (MARKER,))
    assert [one["pid"] for one in found] == [77]
    if hasattr(tool, "_snapshot_uid_processes"):
        assert 77 in tool._snapshot_uid_processes()
