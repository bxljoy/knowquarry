"""The maintainer's switch for Antigravity, and the one `agy` file it allows.

Fake `agy` only. `FakeAgy.switch_on` puts it in place of the tested file.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fake_antigravity import FakeAgy, on_path

from knowquarry import antigravity, batch, engines
from knowquarry.runtime import ErrorCode, RunDiagnostics, RuntimeFailure, Task

MAC = ("darwin", "arm64")
OPTIONS = antigravity.Options("gemini-4-neon", "medium")
TASK = Task(
    "Answer briefly.",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer"],
        "properties": {"answer": {"type": "string"}},
    },
    {"question": "What is BM25?"},
)


@pytest.fixture
def off(tmp_path, monkeypatch):
    """A fake `agy` on PATH, with the engine off."""
    agy = FakeAgy(tmp_path / "agy-bin")
    agy.set(answer={"answer": "A ranking function."})
    monkeypatch.setenv("PATH", on_path(agy))
    monkeypatch.setattr(antigravity, "HOME_WAIT", 0)
    return agy


@pytest.fixture
def fake(off, monkeypatch):
    off.switch_on(monkeypatch)
    return off


def ask():
    return antigravity.call(OPTIONS, TASK, 20, RunDiagnostics())


def change(fake):
    fake.unlock()
    with fake.path.open("a") as stream:
        stream.write("\n# changed\n")
    fake.lock()


def digest(fake):
    return hashlib.sha256(fake.path.read_bytes()).hexdigest()


# The switch


@pytest.mark.parametrize(
    "value, system, words",
    [
        (None, MAC, "by default"),
        ("", MAC, "by default"),
        ("agy", MAC, "full path"),
        ("~/kq/agy", MAC, "full path"),
        ("/kq/agy", ("darwin", "x86_64"), "Apple silicon"),
        ("/kq/agy", ("linux", "arm64"), "Apple silicon"),
        ("/kq/agy", ("linux", "x86_64"), "Apple silicon"),
    ],
)
def test_the_engine_stays_off(value, system, words):
    reason, path = antigravity._read_switch(value, *system)
    assert words in reason and "disabled" in reason and path == ""


def test_a_full_path_on_the_tested_platform_turns_it_on():
    assert antigravity._read_switch("/kq/agy", *MAC) == (None, "/kq/agy")


@pytest.mark.parametrize("value", [None, "/nonexistent/agy"])
def test_the_switch_is_read_once_when_knowquarry_starts(value):
    """In a new process, and without looking at the file."""
    code = (
        "import os, platform, sys\n"
        "sys.platform = 'darwin'; platform.machine = lambda: 'arm64'\n"
        "from knowquarry import antigravity as a\n"
        "os.environ[a.SWITCH] = '/later/agy'\n"
        "print(a.UNAVAILABLE is None, a.CLI)"
    )
    env = {**os.environ} | ({antigravity.SWITCH: value} if value else {})
    found = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout.strip() == (f"True {value}" if value else "False")


def test_the_pinned_file_is_the_one_that_passed_stage_0b():
    assert antigravity.CLI_SHA256 == (
        "13582618a5470511c1fdecfb77f725757076785defb807e6803a06413e43f926"
    )


def test_without_the_switch_nothing_starts_an_agy_from_path(off):
    assert antigravity.UNAVAILABLE and antigravity.CLI == ""
    found = antigravity.detect()
    assert not found["installed"] and found["version"] is None
    assert found["problem"] == ""  # The gate itself, before any look at a file.
    assert antigravity.model_catalog() == {}
    assert antigravity.list_models() is None
    assert antigravity.model_efforts("gemini-4-neon") == ()
    for refused in (
        ask,
        antigravity.sign_in,
        lambda: antigravity.sign_in_with(str(off.path)),
    ):
        with pytest.raises(RuntimeFailure) as caught:
            refused()
        assert caught.value.code is ErrorCode.ENGINE_UNAVAILABLE
    assert off.calls == [] and list(off.home.iterdir()) == []


def test_the_right_file_is_not_enough_while_the_engine_is_off(fake, monkeypatch):
    assert antigravity.file_problem(antigravity.CLI) == ""
    monkeypatch.setattr(antigravity, "UNAVAILABLE", "off")
    assert "turned on" in antigravity.file_problem(antigravity.CLI)


def test_the_switched_on_file_is_used_and_not_the_one_on_path(
    fake, tmp_path, monkeypatch
):
    other = FakeAgy(tmp_path / "other")
    monkeypatch.setenv("PATH", on_path(other))
    assert ask() == {"answer": "A ranking function."}
    assert antigravity.detect()["login"] == "google_ai_plan"
    assert antigravity.model_catalog()
    assert other.calls == [] and len(fake.sent) == 1


# Where the file may be


def renamed(fake):
    return fake.path.rename(fake.path.with_name("antigravity"))


def link_to_file(fake):
    other = fake.folder / "linked"
    other.mkdir()
    (other / "agy").symlink_to(fake.path)
    return other / "agy"


def link_to_folder(fake):
    (fake.folder / "linked").symlink_to(fake.path.parent)
    return fake.folder / "linked" / "agy"


def second_name(fake):
    os.link(fake.path, fake.folder / "second")
    return fake.path


def neighbor(fake):
    (fake.path.parent / ".DS_Store").write_text("")
    return fake.path


def replaced_by_folder(fake):
    fake.path.unlink()
    fake.path.mkdir()
    return fake.path


@pytest.mark.parametrize(
    "arrange, words",
    [
        (renamed, "plain full path"),
        (link_to_file, "a link"),
        (link_to_folder, "a link"),
        (second_name, "second hard link"),
        (neighbor, "something else"),
        (replaced_by_folder, "regular file"),
        (lambda fake: f"{fake.path}/", "plain full path"),
        (lambda fake: f"{fake.path.parent}/./agy", "plain full path"),
        (lambda fake: f"{fake.path.parent}/../agy-only/agy", "plain full path"),
    ],
)
def test_a_file_in_the_wrong_place_is_never_started(fake, monkeypatch, arrange, words):
    fake.unlock()
    path = arrange(fake)
    for one in fake.path.parent.iterdir():
        one.chmod(0o500)
    fake.path.parent.chmod(0o500)
    monkeypatch.setattr(antigravity, "CLI", str(path))
    never_started(fake, words)


@pytest.mark.parametrize("which", ["file", "folder"])
@pytest.mark.parametrize("mode", [0o700, 0o520, 0o502])
def test_a_writable_file_or_folder_is_refused(fake, which, mode):
    (fake.path if which == "file" else fake.path.parent).chmod(mode)
    never_started(fake, "read-only")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS access control lists")
@pytest.mark.parametrize(
    "which, rule",
    [
        ("file", "allow append"),
        ("file", "allow write"),
        ("folder", "allow add_file"),
        ("folder", "allow delete_child"),
    ],
)
@pytest.mark.parametrize("who", ["everyone", "user:_www"])
def test_an_access_control_list_is_refused(fake, who, which, rule):
    """`os.access` misses most of these rules."""
    path = fake.path if which == "file" else fake.path.parent
    subprocess.run(["/bin/chmod", "+a", f"{who} {rule}", str(path)], check=True)
    try:
        never_started(fake, "access control list")
    finally:
        subprocess.run(["/bin/chmod", "-N", str(path)], check=True)
    assert antigravity.file_problem(antigravity.CLI) == ""


def test_a_line_break_in_the_path_is_no_access_rule(tmp_path):
    path = tmp_path.resolve() / "two\nlines" / "agy"
    path.parent.mkdir()
    path.touch()
    path.chmod(0o500)
    path.parent.chmod(0o500)
    try:
        assert antigravity._location_problem(str(path)) == ""
    finally:
        path.parent.chmod(0o700)


@pytest.mark.parametrize(
    "error", [subprocess.TimeoutExpired("ls", 10), subprocess.CalledProcessError(1, "")]
)
def test_unreadable_access_rules_are_refused(fake, monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(antigravity.sys, "platform", "darwin")
    monkeypatch.setattr(antigravity.subprocess, "run", fail)
    assert "can't be read" in antigravity.file_problem(antigravity.CLI)


@pytest.mark.parametrize("lines, refused", [(2, False), (3, True)])
def test_access_rules_are_read_strictly(monkeypatch, lines, refused):
    """Any failure of `ls` counts, and the user's environment can't change its output."""
    seen = []

    def run(argv, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, b"line\n" * lines, b"")

    monkeypatch.setattr(antigravity.sys, "platform", "darwin")
    monkeypatch.setattr(antigravity.subprocess, "run", run)
    assert antigravity._has_access_rules(Path("/a"), Path("/b")) == refused
    assert seen[0]["check"] is True and seen[0]["env"] == {} and seen[0]["timeout"]


def test_root_is_refused(fake, monkeypatch):
    monkeypatch.setattr(antigravity.os, "geteuid", lambda: 0)
    never_started(fake, "runs as root")


@pytest.mark.parametrize("which", ["file", "folder"])
def test_a_file_or_folder_of_another_user_is_refused(fake, monkeypatch, which):
    foreign = fake.path if which == "file" else fake.path.parent
    lstat = Path.lstat

    def other_owner(path):
        found = lstat(path)
        if path != foreign:
            return found
        return os.stat_result([*found[:4], os.getuid() + 1, *found[5:]])

    monkeypatch.setattr(Path, "lstat", other_owner)
    assert "another user" in antigravity.file_problem(antigravity.CLI)


def never_started(fake, words):
    """Refused by every way to start `agy`, with a reason that leads to no installer."""
    problem = antigravity.file_problem(antigravity.CLI)
    assert words in problem
    found = antigravity.detect()
    assert found["problem"] == problem and not found["supported"]
    state = engines.readiness("antigravity", found)
    assert not state.ready and problem in state.detail
    assert "http" not in str(state) and "pdate" not in str(state)
    assert antigravity.model_catalog() == {}
    shutil.rmtree(fake.home)
    for refused in (ask, antigravity.sign_in):
        with pytest.raises(RuntimeFailure) as caught:
            refused()
        assert problem in str(caught.value)
        assert caught.value.code in batch.NOT_SENT
        assert "pdate" not in batch.REASONS[caught.value.code]
    assert not fake.home.exists() and fake.calls == []


# The hash


def test_another_file_is_never_started(fake):
    change(fake)
    never_started(fake, "SHA-256")


def test_a_missing_file_is_never_started(fake):
    fake.unlock()
    fake.path.unlink()
    never_started(fake, "no such file")
    assert not antigravity.detect()["installed"]


def test_an_unreadable_file_is_never_started(fake):
    fake.path.chmod(0o100)
    if os.access(fake.path, os.R_OK):
        pytest.skip("This user can read every file.")
    never_started(fake, "can't be read")


ACTIONS = {
    # Each action, and how often it checks the file.
    "run": (ask, 7),
    "setup": (antigravity.detect, 3),
    "models": (antigravity.model_catalog, 1),
    "sign-in": (antigravity.sign_in, 2),
}


@pytest.mark.parametrize("code", antigravity.FILE_REFUSED)
def test_setup_reports_a_file_that_was_refused_only_for_a_moment(
    fake, monkeypatch, code
):
    """It says nothing about the sign-in, and nothing is started after the refusal."""

    refusals = [antigravity.failure(code, "Refused.")]

    def refuse_once(*args):
        if refusals:
            raise refusals.pop()

    monkeypatch.setattr(antigravity, "_require_file", refuse_once)
    found = antigravity.detect()
    assert "failed for a moment" in found["problem"]
    assert found["login"] == "unavailable" and fake.calls == []


def watch(monkeypatch, before_check=lambda number: None):
    """Every file check and every start of `agy`, in order.

    `run_process` and the sign-in use the same `subprocess.Popen`.
    """
    seen = []
    check, start = antigravity._require_file, antigravity.subprocess.Popen

    def checked(*args):
        before_check(seen.count("check") + 1)
        seen.append("check")
        check(*args)

    def popen(argv, *args, **kwargs):
        # `ps` looks for processes that were left behind.
        if str(argv[0]).endswith("agy"):
            seen.append("start")
        return start(argv, *args, **kwargs)

    monkeypatch.setattr(antigravity, "_require_file", checked)
    monkeypatch.setattr(antigravity.subprocess, "Popen", popen)
    return seen


@pytest.mark.parametrize("name", ACTIONS)
def test_the_file_is_checked_right_before_every_start(fake, monkeypatch, name):
    action, checks = ACTIONS[name]
    seen = watch(monkeypatch)
    action()
    assert seen.count("check") == checks
    starts = [index for index, one in enumerate(seen) if one == "start"]
    assert starts and all(seen[index - 1] == "check" for index in starts)


@pytest.mark.parametrize(
    "name, number",
    [(name, n) for name, (_, count) in ACTIONS.items() for n in range(1, count + 1)],
)
def test_a_file_that_changes_before_any_start_is_not_started(
    fake, monkeypatch, name, number
):
    action, _ = ACTIONS[name]
    seen = watch(monkeypatch, lambda now: change(fake) if now == number else None)
    if name in ("setup", "models"):
        found = action()
        assert found == {} or "SHA-256" in found["problem"]
    else:
        with pytest.raises(RuntimeFailure) as caught:
            action()
        # After the request, the code must not say that nothing was sent.
        sent = name == "run" and number == 7
        assert (caught.value.code not in batch.NOT_SENT) == sent
        assert len(fake.sent) == (1 if sent else 0)
    after = seen[[i for i, one in enumerate(seen) if one == "check"][number - 1] :]
    assert "start" not in after


def test_a_cancel_during_the_last_check_stays_a_cancel(fake, monkeypatch):
    real, versions = antigravity._version_string, []

    def version(*args, **kwargs):
        versions.append(1)
        if len(versions) == 2:
            raise antigravity.failure(ErrorCode.CANCELLED, "Canceled.")
        return real(*args, **kwargs)

    monkeypatch.setattr(antigravity, "_version_string", version)
    with pytest.raises(RuntimeFailure) as caught:
        ask()
    assert caught.value.code is ErrorCode.CANCELLED


# The exception for the Stage 0 tests


def shared(executable, root, approved):
    """Each function that the Stage 0 tools share with KnowQuarry."""
    env = {"HOME": str(root), "PATH": os.defpath}
    settings = root / "settings.json"
    settings.write_text("{}")
    how = {} if approved is None else {"approved_sha256": approved}
    return {
        "_run_preflight": lambda: antigravity._run_preflight(
            [executable, "--version"], env, root, 20, **how
        ),
        "_version_string": lambda: antigravity._version_string(
            executable, env, root, **how
        ),
        "_model_catalog": lambda: antigravity._model_catalog(
            executable, env, root, settings, **how
        ),
        "login_state": lambda: antigravity.login_state(
            executable, env, root, settings, **how
        ),
        "sign_in_with": lambda: antigravity.sign_in_with(executable, **how),
    }


SHARED = (
    "_run_preflight",
    "_version_string",
    "_model_catalog",
    "login_state",
    "sign_in_with",
)


def refuse(fake, tmp_path, name, approved, words):
    with pytest.raises(RuntimeFailure, match=words):
        shared(str(fake.path), tmp_path, approved)[name]()
    assert fake.calls == []


@pytest.mark.parametrize("name", SHARED)
def test_a_test_must_pass_the_right_hash_while_the_engine_is_off(off, tmp_path, name):
    refuse(off, tmp_path, name, None, "turned on")
    refuse(off, tmp_path, name, "0" * 64, "SHA-256")
    for wrong in ("", "abc", digest(off).upper(), digest(off) + "\n", 5):
        refuse(off, tmp_path, name, wrong, "isn't a SHA-256")
    shared(str(off.path), tmp_path, digest(off))[name]()
    # The fake doesn't log a sign-in, but it always makes this folder.
    assert off.calls or (off.home / ".gemini/config/plugins").is_dir()


@pytest.mark.parametrize("name", SHARED)
def test_a_test_hash_never_counts_while_the_engine_is_on(fake, tmp_path, name):
    refuse(fake, tmp_path, name, digest(fake), "while the engine is on")


@pytest.mark.parametrize("name", SHARED)
def test_only_the_switched_on_path_is_started(fake, tmp_path, name):
    other = FakeAgy(tmp_path / "copy")
    with pytest.raises(RuntimeFailure, match="turned on"):
        shared(str(other.path), tmp_path, None)[name]()
    assert other.calls == [] and fake.calls == []
