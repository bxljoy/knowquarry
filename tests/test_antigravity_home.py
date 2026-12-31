"""The separate home that KnowQuarry gives `agy`: its checks, lock, tool hook and sign-in.

Offline, with the fake `agy` only. `tests/conftest.py` moves the home to a temporary folder.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep

import pytest
from fake_antigravity import REAL_TOOL_LIST, FakeAgy, on_path

from knowquarry import antigravity, engines, services
from knowquarry.runtime import ErrorCode, RunDiagnostics, RuntimeFailure, Task

OPTIONS = antigravity.Options("gemini-4-neon", "medium")
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}
TASK = Task("Answer briefly.", SCHEMA, {"question": "What is BM25?"})


@pytest.fixture
def fake(tmp_path, monkeypatch):
    agy = FakeAgy(tmp_path / "agy-bin")
    agy.set(answer={"answer": "A ranking function."})
    monkeypatch.setenv("PATH", on_path(agy))
    agy.switch_on(monkeypatch)
    monkeypatch.setattr(antigravity, "HOME_WAIT", 0)
    return agy


def ask(timeout=20):
    record = RunDiagnostics()
    return antigravity.call(OPTIONS, TASK, timeout, record)


def refused(code, *words):
    with pytest.raises(RuntimeFailure) as caught:
        ask()
    assert caught.value.code is code, caught.value
    for word in words:
        assert word in str(caught.value)


def put(home, name, text="x", mode=0o600):
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


# The place


def test_home_is_private_data_and_never_the_users_own(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", "relative/is/ignored")
    expected = tmp_path.resolve() / ".local/share/knowquarry/antigravity-home"
    assert antigravity.worker_home() == expected
    monkeypatch.delenv("XDG_DATA_HOME")
    assert antigravity.worker_home() == expected
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert antigravity.worker_home().is_relative_to(tmp_path.resolve() / "data")


def test_every_agy_start_of_a_run_uses_it(fake):
    assert ask()["answer"] == "A ranking function."
    assert len(fake.calls) > 3
    assert {call["env"]["HOME"] for call in fake.calls} == {str(fake.home)}


# The checks


@pytest.mark.parametrize(
    "name",
    [
        ".agent",
        ".agents",
        ".gemini/AGENTS.md",
        ".gemini/GEMINI.md",
        ".gemini/antigravity-cli/skills",
        ".gemini/skills",
        ".gemini/config/AGENTS.md",
        ".gemini/config/GEMINI.md",
        ".gemini/config/agents",
        ".gemini/config/agents.json",
        ".gemini/config/global_workflows",
        ".gemini/config/mcp_config.json",
        ".gemini/config/plugins",
        ".gemini/config/plugins.json",
        ".gemini/config/rules",
        ".gemini/config/rules.json",
        ".gemini/config/skills",
        ".gemini/config/skills.json",
        ".gemini/config/workflows",
        ".gemini/config/workflows.json",
    ],
)
def test_anything_that_agy_would_load_blocks_the_run(fake, name):
    # A list of its own, so that a path can't quietly drop out of the adapter's one.
    put(fake.home, name if name.endswith((".md", ".json")) else f"{name}/mine/x.md")
    refused(ErrorCode.AUTH_MISMATCH, "is not empty", "Nothing was sent")
    assert fake.calls == []
    assert antigravity.detect()["login"] == "unsafe_home"
    assert antigravity.model_catalog() == {}


def test_what_real_agy_leaves_behind_is_fine(fake):
    # `stage0c-004`: agy makes this folder itself. `stage0c-005`: the sign-in is 0600.
    (fake.home / ".gemini/config/plugins").mkdir(parents=True)
    put(fake.home, ".gemini/antigravity-cli/oauth-token")
    put(fake.home, ".gemini/antigravity-cli/log.txt", mode=0o644)
    assert ask()["answer"]
    assert antigravity.detect()["login"] == "google_ai_plan"


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644, 0o620])
@pytest.mark.parametrize(
    "name", ["antigravity-cli/oauth-token", "antigravity-unified-session"]
)
def test_a_sign_in_file_that_others_can_open_blocks_the_run(fake, name, mode):
    path = put(fake.home, f".gemini/{name}", "SECRET", mode)
    refused(ErrorCode.AUTH_MISMATCH, "sign-in file")
    assert fake.calls == []
    path.chmod(0o600)
    assert ask()["answer"]


def test_a_linked_sign_in_file_blocks_the_run(fake, tmp_path):
    real = put(tmp_path, "elsewhere")
    (fake.home / ".gemini").mkdir()
    (fake.home / ".gemini/token.json").symlink_to(real)
    refused(ErrorCode.AUTH_MISMATCH, "link")


@pytest.mark.parametrize("mode", [0o750, 0o705, 0o755])
def test_an_open_home_blocks_the_run(fake, mode):
    fake.home.chmod(mode)
    refused(ErrorCode.AUTH_MISMATCH, "only you can open")
    assert fake.calls == []


@pytest.mark.parametrize(
    "name",
    ["", ".gemini", ".gemini/config", ".gemini/antigravity-cli", "knowquarry-hook"],
)
def test_a_linked_folder_blocks_the_run(fake, tmp_path, name):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = fake.home / name if name else fake.home
    if not name:
        link.rmdir()
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)
    refused(ErrorCode.AUTH_MISMATCH)
    assert fake.calls == [] and list(target.iterdir()) == []


def test_a_change_during_the_preflight_blocks_the_request(fake, monkeypatch):
    check = antigravity.check_login

    def and_add_a_skill(*args, **kwargs):
        check(*args, **kwargs)
        put(fake.home, ".gemini/config/skills/late/SKILL.md")

    monkeypatch.setattr(antigravity, "check_login", and_add_a_skill)
    refused(ErrorCode.AUTH_MISMATCH, "Nothing was sent")
    assert fake.sent == []


def test_without_a_sign_in_nothing_is_made_or_sent(fake):
    fake.home.rmdir()
    refused(ErrorCode.AUTH_MISMATCH, "knowquarry setup", "Nothing was sent")
    assert fake.calls == []
    found = antigravity.detect()
    assert (found["version"], found["login"]) == ("1.6.4", "signed_out")
    assert antigravity.model_catalog() == {}
    assert not fake.home.exists()
    # Only the version was read, and in a home that is gone again.
    (call,) = fake.calls
    assert call["args"][-1] == "--version"
    assert not Path(call["env"]["HOME"]).exists()


def test_ai_credits_are_turned_off_and_other_settings_kept(fake):
    path = put(
        fake.home,
        ".gemini/config/config.json",
        '{"userSettings":{"useAiCredits":true,"theme":"dark"}}',
    )
    assert ask()["answer"]
    assert json.loads(path.read_text()) == {
        "userSettings": {"useAiCredits": False, "theme": "dark"}
    }
    other = fake.home / ".gemini/antigravity-cli/settings.json"
    assert json.loads(other.read_text()) == {"useG1Credits": False}


@pytest.mark.parametrize("text", ["not json", "[]", '{"userSettings": 1}'])
def test_unreadable_credit_settings_block_the_run(fake, text):
    path = put(fake.home, ".gemini/config/config.json", text)
    refused(ErrorCode.AUTH_MISMATCH, "could not be read")
    assert fake.calls == [] and path.read_text() == text


@pytest.mark.parametrize("kind", ["folder", "unreadable"])
def test_credit_settings_that_cannot_be_changed_block_the_run(fake, kind):
    path = fake.home / ".gemini/config/config.json"
    if kind == "folder":
        path.mkdir(parents=True)
    else:
        put(fake.home, ".gemini/config/config.json", "{}")
        path.chmod(0)
    refused(ErrorCode.AUTH_MISMATCH, "could not be read or changed")
    assert fake.calls == []


@pytest.mark.parametrize("name", ["oauth-tokens", "oauth-token.json", "sessions"])
def test_links_out_of_the_home_block_the_run(fake, tmp_path, name):
    put(tmp_path, "open/oauth-token", mode=0o644)
    (fake.home / ".gemini").mkdir()
    (fake.home / ".gemini" / name).symlink_to(tmp_path / "open")
    refused(ErrorCode.AUTH_MISMATCH, "link")
    assert fake.calls == []


def test_links_inside_the_home_are_fine(fake):
    put(fake.home, ".gemini/antigravity-cli/logs/1.log")
    (fake.home / ".gemini/antigravity-cli/latest.log").symlink_to("logs/1.log")
    assert ask()["answer"]


def test_a_pipe_in_place_of_a_rules_file_blocks_the_run(fake):
    (fake.home / ".gemini").mkdir()
    os.mkfifo(fake.home / ".gemini/GEMINI.md")
    refused(ErrorCode.AUTH_MISMATCH, "GEMINI.md")


def test_a_home_of_another_user_blocks_the_run(fake, monkeypatch):
    monkeypatch.setattr(antigravity.os, "getuid", lambda: os.stat(fake.home).st_uid + 1)
    # The same user owns the fake `agy`, which has its own check.
    monkeypatch.setattr(antigravity, "_location_problem", lambda executable: "")
    refused(ErrorCode.AUTH_MISMATCH, "only you can open")


def test_the_users_own_home_is_never_used(fake, monkeypatch):
    monkeypatch.setenv("HOME", str(fake.home))
    refused(ErrorCode.AUTH_MISMATCH, "your own home")
    assert fake.calls == [] and list(fake.home.iterdir()) == []


def test_a_linked_parent_blocks_the_run_and_setup(fake, tmp_path):
    parent = fake.home.parent
    parent.rename(tmp_path / "moved")
    parent.symlink_to(tmp_path / "moved")
    refused(ErrorCode.AUTH_MISMATCH)
    assert antigravity.detect()["login"] == "unsafe_home"
    assert antigravity.model_catalog() == {}


@pytest.mark.parametrize("create", [False, True])
def test_a_file_in_place_of_the_home_is_reported(fake, create):
    fake.home.rmdir()
    fake.home.write_text("not a folder")
    with pytest.raises(RuntimeFailure) as caught, antigravity.open_home(create=create):
        pass
    assert caught.value.code is ErrorCode.AUTH_MISMATCH


def test_an_error_of_the_caller_is_not_blamed_on_the_home(fake):
    with pytest.raises(FileNotFoundError), antigravity.open_home():
        Path("/nonexistent/file").read_text()


@pytest.mark.parametrize("start", ["detect", "model_catalog", "sign_in"])
def test_another_hooks_file_is_replaced_before_agy_starts(fake, monkeypatch, start):
    path = put(fake.home, antigravity.HOOKS_FILE, '{"mine": {}}')
    put(fake.home, antigravity.HOOK_LOG, "old", mode=0o644)
    seen = []
    if start == "sign_in":
        signing_in(fake, monkeypatch, after=lambda home: seen.append(path.read_text()))
    else:
        check = antigravity._run_preflight

        def watch(*args, **kwargs):
            seen.append(path.read_text())
            return check(*args, **kwargs)

        monkeypatch.setattr(antigravity, "_run_preflight", watch)
    getattr(antigravity, start)()
    assert seen and all("knowquarry-no-tools" in text for text in seen)
    # Loose permissions of an old log or hook file don't reject a good answer.
    assert antigravity.hook_failure(fake.home) is None


# The lock


def test_setup_shows_that_the_home_is_in_use(fake):
    with antigravity.open_home():
        found = antigravity.detect()
        assert (found["version"], found["login"]) == ("1.6.4", "in_use")
        with pytest.raises(RuntimeFailure) as caught:
            antigravity.model_catalog()  # Not an empty list: nothing was looked up.
        assert caught.value.code is ErrorCode.BUSY
        assert str(fake.home) not in {call["env"]["HOME"] for call in fake.calls}
    state = engines.readiness("antigravity", found)
    assert not state.ready and "busy" in str(state)


def test_checks_of_the_same_app_wait_for_each_other(fake):
    """The review screens check the sign-in and list the models at the same time."""
    fake.set(login_status_seconds=0.3)
    together = threading.Barrier(4)

    def start(check):
        together.wait()
        return check()

    with ThreadPoolExecutor(4) as pool:
        checks = [antigravity.detect, antigravity.model_catalog] * 2
        first, models, second, more = pool.map(start, checks)
    assert first["login"] == second["login"] == "google_ai_plan"
    assert "gemini-4-neon" in models and models == more


def test_a_failed_check_does_not_block_the_next_one(fake, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("broken")

    with monkeypatch.context() as patched:
        patched.setattr(antigravity, "open_home", broken)
        for check in (antigravity.detect, antigravity.model_catalog):
            with pytest.raises(OSError):
                check()
    assert antigravity.detect()["login"] == "google_ai_plan"
    assert antigravity.model_catalog()


def test_a_second_run_or_sign_in_is_refused(fake):
    with antigravity.open_home():
        refused(ErrorCode.BUSY, "Nothing was sent")
        with pytest.raises(RuntimeFailure) as caught:
            antigravity.sign_in()
        assert caught.value.code is ErrorCode.BUSY
        assert fake.calls == []
    assert ask()["answer"]


def test_the_lock_is_held_until_the_hook_log_is_read(fake, monkeypatch):
    seen = []

    def note(name):
        real = getattr(antigravity, name)

        def wrapped(*args, **kwargs):
            with pytest.raises(RuntimeFailure) as caught, antigravity.open_home():
                pass
            seen.append((name, caught.value.code))
            return real(*args, **kwargs)

        monkeypatch.setattr(antigravity, name, wrapped)

    for name in ("install_hook", "run_process", "hook_failure"):
        note(name)
    assert ask()["answer"]
    assert seen == [
        (name, ErrorCode.BUSY)
        # The hook is checked before the request, after the run and after the version check.
        for name in (
            "install_hook",
            "hook_failure",
            "run_process",
            "hook_failure",
            "hook_failure",
        )
    ]


def in_check(monkeypatch):
    """Events that say when a check holds the home, and that let it go on."""
    entered, leave = threading.Event(), threading.Event()
    real = antigravity.login_state

    def login_state(*args, **kwargs):
        if antigravity._CHECKS.locked() and not entered.is_set():
            entered.set()
            assert leave.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(antigravity, "login_state", login_state)
    return entered, leave


def until_waiting():
    until = monotonic() + 20
    while not antigravity._WAITING_RUNS:
        assert monotonic() < until
        sleep(0.01)


def test_a_run_goes_before_queued_checks(fake, monkeypatch):
    """Checks that follow each other at once would use up the time a run waits."""
    monkeypatch.setattr(antigravity, "HOME_WAIT", 0)
    entered, leave = in_check(monkeypatch)
    order, real = [], antigravity.run_process

    def run_process(*args, **kwargs):
        order.append("run")
        return real(*args, **kwargs)

    monkeypatch.setattr(antigravity, "run_process", run_process)

    def check():
        login = antigravity.detect()["login"]
        order.append(login)
        return login

    with ThreadPoolExecutor(5) as pool:
        first = pool.submit(check)
        assert entered.wait(20)
        run = pool.submit(ask)
        until_waiting()
        queued = [pool.submit(check) for _ in range(3)]
        leave.set()
        assert run.result()["answer"]
        assert first.result() == "google_ai_plan"
        # None of them held the home while the run waited or worked.
        assert "google_ai_plan" not in order[1 : order.index("run")]
        assert "in_use" in [one.result() for one in queued]
    assert antigravity._WAITING_RUNS == []
    assert antigravity.detect()["login"] == "google_ai_plan"


def test_a_check_gives_way_to_a_waiting_run(fake, monkeypatch):
    monkeypatch.setattr(antigravity, "_WAITING_RUNS", [object()])
    assert antigravity.detect()["login"] == "in_use"
    for probe in (antigravity.model_catalog, antigravity.list_models):
        with pytest.raises(RuntimeFailure) as caught:
            probe()
        assert caught.value.code is ErrorCode.BUSY


def test_a_busy_check_doesnt_hold_up_the_others(fake, monkeypatch):
    """Reading only the version needs no home, so other checks don't wait for it."""
    held, real = [], antigravity._version_string

    def version(*args, **kwargs):
        held.append(antigravity._CHECKS.locked())
        return real(*args, **kwargs)

    monkeypatch.setattr(antigravity, "_version_string", version)
    with antigravity.open_home():
        assert antigravity.detect()["login"] == "in_use"
    assert held == [False]


@pytest.mark.parametrize("start", ["run", "sign_in"])
def test_a_run_or_sign_in_waits_for_a_check_but_not_for_another_run(
    fake, monkeypatch, start
):
    monkeypatch.setattr(antigravity, "HOME_WAIT", 0)
    begin = ask
    if start == "sign_in":
        signing_in(fake, monkeypatch)
        begin = antigravity.sign_in
    entered, leave = in_check(monkeypatch)
    with ThreadPoolExecutor(2) as pool:
        check = pool.submit(antigravity.detect)
        assert entered.wait(20)
        run = pool.submit(begin)
        until_waiting()
        sleep(0.3)  # Longer than one look at the lock.
        assert not run.done()
        leave.set()
        run.result()
        assert check.result()["login"] == "google_ai_plan"
    with antigravity.open_home(), pytest.raises(RuntimeFailure) as caught:
        begin()
    assert caught.value.code is ErrorCode.BUSY
    assert antigravity._WAITING_RUNS == []


def test_a_run_waits_no_longer_than_its_time_limit(fake, monkeypatch):
    entered, leave = in_check(monkeypatch)
    with ThreadPoolExecutor(1) as pool:
        check = pool.submit(antigravity.detect)
        assert entered.wait(20)
        with pytest.raises(RuntimeFailure) as caught:
            ask(timeout=0.3)
        assert caught.value.code is ErrorCode.BUSY
        leave.set()
        check.result()
    assert antigravity._WAITING_RUNS == [] and fake.sent == []


def test_canceling_while_waiting_leaves_nothing_behind(fake, monkeypatch):
    monkeypatch.setattr(antigravity, "HOME_WAIT", 20)
    cancel = threading.Event()
    with antigravity.open_home(), ThreadPoolExecutor(1) as pool:
        record = RunDiagnostics(cancel=cancel)
        run = pool.submit(antigravity.call, OPTIONS, TASK, 20, record)
        until_waiting()
        cancel.set()
        assert run.exception().code is ErrorCode.CANCELLED
    assert antigravity._WAITING_RUNS == []


def test_a_run_canceled_before_it_starts_changes_nothing(fake):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RuntimeFailure) as caught:
        antigravity.call(OPTIONS, TASK, 20, RunDiagnostics(cancel=cancel))
    assert caught.value.code is ErrorCode.CANCELLED
    assert fake.calls == [] and not (fake.home / antigravity.HOOKS_FILE).exists()


# The copies that `agy` saves


def copies(home):
    """Every file with text from the request. The fake saves them as the real one does."""
    found = []
    for path in home.rglob("*"):
        try:
            if path.is_file() and b"What is BM25?" in path.read_bytes():
                found.append(path)
        except FileNotFoundError:
            pass  # KnowQuarry replaces its own files while a run starts.
    return found


def keep_copies(monkeypatch):
    monkeypatch.setattr(antigravity, "delete_copies", lambda home: True)


def test_the_fake_saves_copies_like_the_real_one(fake, monkeypatch):
    keep_copies(monkeypatch)
    ask()
    assert len(copies(fake.home)) == 5


def test_a_run_leaves_no_copies_and_keeps_the_sign_in(fake):
    token = put(fake.home, ".gemini/antigravity-cli/antigravity-oauth-token-unified")
    other = put(fake.home, ".gemini/antigravity-cli/log/cli.log")
    cached = put(fake.home, ".gemini/antigravity-cli/cache/onboarding.json")
    assert ask()["answer"]
    assert copies(fake.home) == [] and cached.read_text() == "x"
    for name in antigravity.SAVED_COPIES:
        assert not (fake.home / ".gemini/antigravity-cli" / name).exists()
    assert token.read_text() == other.read_text() == "x"


@pytest.mark.parametrize(
    "changes",
    [
        {"exit_code": 3},
        {"raw_stdout": ""},
        {"tool_calls": 1},
        {"answer": "no JSON"},
        {"seconds": 30},
    ],
)
def test_a_failed_run_leaves_no_copies(fake, changes):
    fake.set(**changes)
    with pytest.raises(RuntimeFailure):
        ask(timeout=2)
    assert len(fake.sent) == 1
    assert copies(fake.home) == []


def test_a_canceled_run_leaves_no_copies(fake):
    fake.set(seconds=30)
    cancel = threading.Event()
    with ThreadPoolExecutor(1) as pool:
        record = RunDiagnostics(cancel=cancel)
        run = pool.submit(antigravity.call, OPTIONS, TASK, 20, record)
        while not copies(fake.home):
            assert not run.done(), run.result()
            sleep(0.01)
        cancel.set()
        assert run.exception().code is ErrorCode.CANCELLED
    assert copies(fake.home) == []


@pytest.mark.parametrize("start", ["detect", "model_catalog"])
def test_copies_of_a_killed_run_are_deleted_by_the_next_check(fake, monkeypatch, start):
    with monkeypatch.context() as patched:
        keep_copies(patched)
        ask()
    assert copies(fake.home)
    assert getattr(antigravity, start)()
    assert copies(fake.home) == []


@pytest.mark.parametrize("what", ["changed", "missing"])
def test_copies_are_deleted_even_if_the_file_is_refused(fake, monkeypatch, what):
    with monkeypatch.context() as patched:
        keep_copies(patched)
        ask()
    assert copies(fake.home)
    fake.unlock()
    if what == "missing":
        fake.path.unlink()
    else:
        fake.path.write_text("#!/bin/sh\nexit 1\n")
    calls = len(fake.calls)
    found = antigravity.detect()
    assert found["problem"] and found["installed"] is (what == "changed")
    assert copies(fake.home) == []
    assert len(fake.calls) == calls


def test_copies_that_stay_keep_the_answer_but_stop_the_next_run(fake, monkeypatch):
    delete = shutil.rmtree

    def broken(path, *args, **kwargs):
        if Path(path).name == "brain":
            raise PermissionError("no")
        delete(path, *args, **kwargs)

    record = RunDiagnostics()
    with monkeypatch.context() as patched:
        patched.setattr(antigravity.shutil, "rmtree", broken)
        assert antigravity.call(OPTIONS, TASK, 20, record)["answer"]
        assert record.notice == antigravity.COPIES_LEFT
        # The others are still deleted.
        assert {"brain"} == {
            path.relative_to(fake.home / ".gemini/antigravity-cli").parts[0]
            for path in copies(fake.home)
        }
        found = antigravity.detect()
        assert found["login"] == "unsafe_home"
        state = engines.readiness("antigravity", found)
        assert not state.ready and "delete" in state.hint
        assert antigravity.model_catalog() == {}
        with pytest.raises(RuntimeFailure, match="can't be deleted"):
            antigravity.sign_in()
        assert antigravity.clean_up() == antigravity.COPIES_LEFT
        refused(ErrorCode.AUTH_MISMATCH, "can't be deleted", "Nothing was sent")
        assert len(fake.sent) == 1
    assert ask()["answer"]
    assert copies(fake.home) == []


def saved_text(home):
    return put(home, ".gemini/antigravity-cli/brain/own/text.jsonl")


@pytest.mark.parametrize(
    "name", ["", ".gemini", ".gemini/antigravity-cli", ".gemini/antigravity-cli/brain"]
)
def test_deleting_copies_never_follows_a_link(tmp_path, name):
    real, home = tmp_path / "real", tmp_path / "home"
    kept = saved_text(real / "x")
    link = home / name if name else home
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(real / "x" / name)
    assert not antigravity.delete_copies(home)
    assert kept.read_text() == "x" and link.is_symlink()


def test_a_linked_cache_folder_is_no_success_and_saves_no_other_copy(tmp_path):
    kept = put(tmp_path / "own", "conversation_metadata.json")
    copy = saved_text(tmp_path / "home")
    link = tmp_path / "home/.gemini/antigravity-cli/cache"
    link.symlink_to(tmp_path / "own")
    assert not antigravity.delete_copies(tmp_path / "home")
    assert kept.read_text() == "x" and link.is_symlink() and not copy.exists()


@pytest.mark.parametrize("what", ["folder", "file", "link"])
def test_a_cached_copy_that_cant_be_deleted_is_no_success(tmp_path, what):
    cache = tmp_path / ".gemini/antigravity-cli/cache"
    copy = cache / "conversation_metadata.json"
    if what == "folder":
        put(copy, "text.json")
    elif what == "file":
        put(cache, copy.name)
    else:
        cache.mkdir(parents=True)
        copy.symlink_to(put(tmp_path, "own.txt"))
    cache.chmod(0o500)
    try:
        assert not antigravity.delete_copies(tmp_path)
        assert os.path.lexists(copy)
    finally:
        cache.chmod(0o700)
    # A link is never removed, because copies could be behind it.
    assert antigravity.delete_copies(tmp_path) is (what != "link")
    assert os.path.lexists(copy) is (what == "link")


def test_no_open_folder_is_left_behind(tmp_path):
    put(tmp_path, ".gemini/antigravity-cli/cache/conversation_metadata.json")
    before = len(os.listdir("/dev/fd"))
    for _ in range(5):
        assert antigravity.delete_copies(tmp_path)
    assert len(os.listdir("/dev/fd")) == before


def test_copies_behind_a_linked_parent_or_in_the_users_home_stay(tmp_path, monkeypatch):
    kept = saved_text(tmp_path / "real/home")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert not antigravity.delete_copies(tmp_path / "link/home")
    monkeypatch.setenv("HOME", str(tmp_path / "real/home"))
    assert not antigravity.delete_copies(tmp_path / "real/home")
    assert kept.read_text() == "x"


def test_copies_are_deleted_even_if_the_users_home_is_missing(tmp_path, monkeypatch):
    kept = saved_text(tmp_path / "home")
    monkeypatch.setenv("HOME", str(tmp_path / "missing"))
    assert antigravity.delete_copies(tmp_path / "home")
    assert not kept.exists()


@pytest.mark.parametrize("name", ["parent", ".gemini", ".gemini/antigravity-cli"])
def test_a_folder_replaced_by_a_link_during_the_run(fake, tmp_path, name):
    """What the link leads to stays, and the user is told that copies may be left."""
    outside = tmp_path / "outside"
    kept = saved_text(outside / fake.home.name)
    record = RunDiagnostics()
    with antigravity.open_home(wait=0, record=record) as home:
        path = home.parent if name == "parent" else home / name
        path.mkdir(exist_ok=True)
        path.rename(tmp_path / "moved")
        path.symlink_to(outside if name == "parent" else outside / home.name / name)
    assert record.notice == antigravity.COPIES_LEFT
    assert kept.read_text() == "x"


@pytest.mark.parametrize("name", [".gemini", ".gemini/antigravity-cli"])
@pytest.mark.parametrize("mode", [0o600, 0o400, 0o000])
def test_a_folder_that_cant_be_opened_is_no_success(tmp_path, name, mode):
    kept = saved_text(tmp_path)
    (tmp_path / name).chmod(mode)
    try:
        assert not antigravity.delete_copies(tmp_path)
    finally:
        (tmp_path / name).chmod(0o700)
    assert kept.exists()


def test_one_locked_copy_doesnt_save_the_others(tmp_path):
    brain = tmp_path / ".gemini/antigravity-cli/brain"
    for number in range(10):
        put(brain, f"{number}/text.jsonl")
    (brain / "5").chmod(0o500)
    try:
        assert not antigravity.delete_copies(tmp_path)
        assert [path.name for path in brain.iterdir()] == ["5"]
    finally:
        (brain / "5").chmod(0o700)
    assert antigravity.delete_copies(tmp_path) and not brain.exists()


def test_every_file_of_the_index_is_deleted(tmp_path, monkeypatch):
    folder = tmp_path / ".gemini/antigravity-cli"
    for end in ("", "-journal", "-shm", "-wal"):
        put(folder, f"conversation_summaries.db{end}")
    (folder / "conversations").mkdir()
    (folder / "conversations/a.db").symlink_to(put(tmp_path, "own.txt"))
    with monkeypatch.context() as patched:

        def broken(*args, **kwargs):
            raise PermissionError("no")

        patched.setattr(antigravity.os, "unlink", broken)
        assert not antigravity.delete_copies(tmp_path)
    assert antigravity.delete_copies(tmp_path)
    assert list(folder.iterdir()) == [] and (tmp_path / "own.txt").exists()


def killed(fake, monkeypatch):
    """The state after KnowQuarry was killed during a run."""
    with monkeypatch.context() as patched:
        keep_copies(patched)
        ask()
    assert copies(fake.home)


@pytest.mark.parametrize("name", [".gemini/GEMINI.md", "brain"])
def test_an_unsafe_home_doesnt_keep_the_copies(fake, monkeypatch, name):
    killed(fake, monkeypatch)
    if name == "brain":  # It looks like a sign-in file that others can read.
        name = ".gemini/antigravity-cli/brain/x/my-token.txt"
        put(fake.home, name, mode=0o644)
        assert antigravity.detect()["login"] == "google_ai_plan"
    else:
        put(fake.home, name)
        assert antigravity.detect()["login"] == "unsafe_home"
    assert copies(fake.home) == []


@pytest.mark.parametrize("start", ["run", "off"])
def test_copies_are_deleted_without_a_usable_engine(fake, monkeypatch, start):
    killed(fake, monkeypatch)
    calls = len(fake.calls)
    if start == "off":
        monkeypatch.setattr(antigravity, "UNAVAILABLE", "It is off.")
        hook = (fake.home / antigravity.HOOKS_FILE).stat().st_mtime_ns
        checks, _ = services.environment_checks()
        assert "Antigravity copies" not in [check.name for check in checks]
        assert (fake.home / antigravity.HOOKS_FILE).stat().st_mtime_ns == hook
    else:
        fake.unlock()
        fake.path.unlink()
        with pytest.raises(RuntimeFailure):
            ask()
    assert copies(fake.home) == [] and len(fake.calls) == calls


def test_a_failed_cleanup_is_reported_even_if_the_engine_is_off(fake, monkeypatch):
    killed(fake, monkeypatch)
    monkeypatch.setattr(antigravity, "delete_copies", lambda home: False)
    with monkeypatch.context() as patched:
        patched.setattr(antigravity, "UNAVAILABLE", "It is off.")
        rows = {one.name: one for one in services.environment_checks()[0]}
        assert rows["Antigravity copies"].status == "warning"
        assert "couldn't be deleted" in rows["Antigravity copies"].detail
        assert not rows["Antigravity copies"].detail.endswith(
            "."
        )  # The screen adds it.
    fake.unlock()
    fake.path.unlink()
    assert "couldn't be deleted" in antigravity.detect()["problem"]
    record = RunDiagnostics()
    with pytest.raises(RuntimeFailure):
        antigravity.call(OPTIONS, TASK, 20, record)
    assert record.notice == antigravity.COPIES_LEFT


def test_cleaning_up_leaves_an_active_run_alone_and_makes_nothing(fake):
    with antigravity.open_home() as home:
        kept = saved_text(home)
        assert antigravity.clean_up() == "" and kept.exists()
    shutil.rmtree(fake.home.parent)
    assert antigravity.clean_up() == "" and not fake.home.parent.exists()


def test_a_check_that_leaves_copies_isnt_a_success(fake, monkeypatch):
    results = iter([True, False])
    monkeypatch.setattr(antigravity, "delete_copies", lambda home: next(results))
    assert antigravity.detect()["login"] == "unsafe_home"


def test_a_failed_run_keeps_its_error_and_adds_the_notice(fake, monkeypatch):
    fake.set(exit_code=1)
    results = iter([True, False])
    monkeypatch.setattr(antigravity, "delete_copies", lambda home: next(results))
    record = RunDiagnostics()
    with pytest.raises(RuntimeFailure) as caught:
        antigravity.call(OPTIONS, TASK, 20, record)
    assert caught.value.code is ErrorCode.PROCESS_FAILED
    assert record.notice == antigravity.COPIES_LEFT


# The hook


def run_hook(home, data):
    hooks = json.loads((home / antigravity.HOOKS_FILE).read_text())
    ((rule,),) = (group["PreToolUse"] for group in hooks.values())
    assert rule["matcher"] == "*"
    (hook,) = rule["hooks"]
    return subprocess.run(
        ["/bin/sh", "-c", hook["command"]],
        input=data,
        capture_output=True,
        timeout=hook["timeout"],
        check=False,
    )


def test_the_hook_reads_all_of_a_large_input(tmp_path):
    """`subprocess.run` hides a broken pipe, so this writes to the hook directly."""
    (tmp_path / ".gemini/config").mkdir(parents=True)
    antigravity.install_hook(tmp_path)
    with subprocess.Popen(
        ["/bin/sh", str(tmp_path / antigravity.HOOK_SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        process.stdin.write(b"x" * 300_000)
        process.stdin.close()
        assert json.loads(process.stdout.read())["decision"] == "deny"


@pytest.mark.parametrize("size", [0, 10, 300_000])
def test_the_hook_denies_and_keeps_nothing_of_its_input(tmp_path, size):
    home = tmp_path / 'it\'s a "home" $HOME'
    (home / ".gemini/config").mkdir(parents=True)
    antigravity.install_hook(home)
    assert antigravity.hook_failure(home) is None
    done = run_hook(home, b"SECRET"[: size or 0] * max(1, size // 6))
    assert done.returncode == 0 and done.stderr == b""
    assert json.loads(done.stdout)["decision"] == "deny"
    assert (home / antigravity.HOOK_LOG).read_text() == "tool call\n"
    assert antigravity.hook_failure(home).code is ErrorCode.TOOL_USE_DETECTED
    for path in home.rglob("*"):
        assert path.is_dir() or b"SECRET" not in path.read_bytes()
        assert path.is_dir() or stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_hook_still_denies_when_its_log_is_gone(tmp_path):
    (tmp_path / ".gemini/config").mkdir(parents=True)
    antigravity.install_hook(tmp_path)
    log = tmp_path / antigravity.HOOK_LOG
    log.unlink()
    log.mkdir()
    done = run_hook(tmp_path, b"x" * 200_000)
    assert json.loads(done.stdout)["decision"] == "deny" and done.returncode == 0
    assert antigravity.hook_failure(tmp_path).code is ErrorCode.TOOL_USE_DETECTED


def test_the_real_tool_catalog_is_accepted_with_a_silent_hook(fake):
    assert len(REAL_TOOL_LIST) == 60
    assert ask()["answer"]
    assert fake.sent[0]["hook_replies"] == []


def test_a_denied_tool_rejects_an_otherwise_good_answer(fake):
    fake.set(tool_calls=2)
    refused(ErrorCode.TOOL_USE_DETECTED, "tried to use a tool")
    replies = fake.sent[0]["hook_replies"]
    assert [json.loads(out)["decision"] for _, out in replies] == ["deny", "deny"]
    # The next run starts with an empty log.
    fake.set(tool_calls=0)
    assert ask()["answer"]


@pytest.mark.parametrize(
    "also", [{"raw_stdout": ""}, {"exit_code": 3}, {"exit_code": 0, "seconds": 30}]
)
def test_a_tool_attempt_wins_over_how_the_run_failed(fake, also):
    fake.set(tool_calls=1, **also)
    with pytest.raises(RuntimeFailure) as caught:
        ask(timeout=3)
    assert caught.value.code is ErrorCode.TOOL_USE_DETECTED


@pytest.mark.parametrize("name", [antigravity.HOOKS_FILE, antigravity.HOOK_SCRIPT])
@pytest.mark.parametrize("content", [None, "{}"])
def test_a_changed_hook_rejects_the_answer(fake, name, content):
    fake.set(break_hook=name, break_hook_with=content)
    refused(ErrorCode.PROVIDER_ERROR, "changed during the run")


@pytest.mark.parametrize("name", [antigravity.HOOKS_FILE, antigravity.HOOK_SCRIPT])
@pytest.mark.parametrize("fails", [{}, {"seconds": 30}])
def test_a_removed_hook_does_not_hide_a_tool_attempt(fake, name, fails):
    fake.set(tool_calls=1, break_hook=name, **fails)
    with pytest.raises(RuntimeFailure) as caught:
        ask(timeout=3)
    assert caught.value.code is ErrorCode.TOOL_USE_DETECTED


@pytest.mark.parametrize("name", [antigravity.HOOKS_FILE, antigravity.HOOK_SCRIPT])
@pytest.mark.parametrize("kind", ["open to others", "link"])
def test_an_unsafe_hook_file_counts_as_changed(tmp_path, name, kind):
    (tmp_path / ".gemini/config").mkdir(parents=True)
    antigravity.install_hook(tmp_path)
    path = tmp_path / name
    if kind == "link":
        path.rename(tmp_path / "same-content")
        path.symlink_to(tmp_path / "same-content")
    else:
        path.chmod(0o666)
    assert antigravity.hook_failure(tmp_path).code is ErrorCode.PROVIDER_ERROR


@pytest.mark.parametrize("kind", ["open to others", "link"])
def test_an_unsafe_log_counts_as_a_tool_call(tmp_path, kind):
    (tmp_path / ".gemini/config").mkdir(parents=True)
    antigravity.install_hook(tmp_path)
    log = tmp_path / antigravity.HOOK_LOG
    if kind == "link":
        log.unlink()
        log.symlink_to(put(tmp_path, "empty", ""))
    else:
        log.chmod(0o666)
    assert antigravity.hook_failure(tmp_path).code is ErrorCode.TOOL_USE_DETECTED


def test_a_deleted_log_rejects_the_answer(fake):
    fake.set(break_hook=antigravity.HOOK_LOG)
    refused(ErrorCode.PROVIDER_ERROR, "changed during the run")


@pytest.mark.parametrize(
    "name",
    [antigravity.HOOKS_FILE, antigravity.HOOK_SCRIPT, antigravity.HOOK_LOG],
)
@pytest.mark.parametrize("kind", ["folder", "link"])
def test_a_hook_that_cannot_be_written_sends_nothing(fake, tmp_path, name, kind):
    path = fake.home / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = put(tmp_path, "target", "untouched")
    if kind == "folder":
        path.mkdir()
    else:
        path.symlink_to(target)
    refused(ErrorCode.AUTH_MISMATCH, "Nothing was sent")
    assert fake.sent == [] and target.read_text() == "untouched"


# The sign-in


def signing_in(fake, monkeypatch, platform="darwin", after=lambda home: None):
    started = []

    def run(argv, *, env, cwd, check):
        started.append((argv, env))
        after(Path(env["HOME"]))

    # `ls` reads the access rules. It isn't the sign-in, and Linux has another one.
    monkeypatch.setattr(antigravity, "_has_access_rules", lambda *paths: False)
    monkeypatch.setattr(antigravity.sys, "platform", platform)
    monkeypatch.setattr(antigravity.subprocess, "run", run)
    return started


def test_sign_in_uses_the_private_home_and_explains_itself(fake, monkeypatch, capsys):
    fake.home.rmdir()
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    old = os.umask(0)
    try:
        started = signing_in(fake, monkeypatch)
        antigravity.sign_in()
    finally:
        os.umask(old)
    ((argv, env),) = started
    assert argv == [str(fake.path), "--no-server", "login"]
    assert env["HOME"] == str(fake.home) and "GEMINI_API_KEY" not in env
    assert stat.S_IMODE(fake.home.stat().st_mode) == 0o700
    said = capsys.readouterr().out
    assert str(fake.home) in said
    assert "click Cancel, not Reset To Defaults" in said


def test_keychain_advice_is_only_for_macos(fake, monkeypatch, capsys):
    signing_in(fake, monkeypatch, platform="linux")
    antigravity.sign_in()
    assert "Keychain" not in capsys.readouterr().out


def test_sign_in_reports_a_file_that_others_can_open(fake, monkeypatch):
    signing_in(
        fake,
        monkeypatch,
        after=lambda home: put(home, ".gemini/oauth-token", mode=0o644),
    )
    with pytest.raises(RuntimeFailure) as caught:
        antigravity.sign_in()
    assert "sign-in file" in str(caught.value)


def test_the_gate_blocks_the_sign_in_too(fake, monkeypatch):
    started = signing_in(fake, monkeypatch)
    monkeypatch.setattr(antigravity, "UNAVAILABLE", "off")
    fake.home.rmdir()
    with pytest.raises(RuntimeFailure):
        antigravity.sign_in()
    assert started == [] and not fake.home.exists()


def test_sign_in_without_agy(fake, monkeypatch):
    monkeypatch.setattr(antigravity, "CLI", "/nonexistent/agy")
    with pytest.raises(RuntimeFailure) as caught:
        antigravity.sign_in()
    assert caught.value.code is ErrorCode.EXECUTABLE_MISSING


# Each check by itself, where another one would also stop the run


def test_a_home_behind_a_link_is_a_problem(fake, tmp_path):
    (tmp_path / "link").symlink_to(fake.home.parent)
    through = tmp_path / "link" / fake.home.name
    assert "reached through a link" in antigravity.home_problem(through)


@pytest.mark.parametrize(
    "name", [".gemini", ".gemini/antigravity-cli", "knowquarry-hook"]
)
def test_a_folder_linked_within_the_home_is_a_problem(fake, name):
    (fake.home / "other").mkdir()
    (fake.home / name).parent.mkdir(exist_ok=True)
    (fake.home / name).symlink_to(fake.home / "other")
    assert "not a real folder" in antigravity.home_problem(fake.home)


# Replacing files that are already there


@pytest.mark.parametrize(
    "name", [antigravity.HOOKS_FILE, antigravity.HOOK_SCRIPT, antigravity.HOOK_LOG]
)
def test_a_file_that_shares_its_content_with_another_one_is_left_alone(
    fake, tmp_path, name
):
    outside = put(tmp_path, "mine", "keep this")
    path = fake.home / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.hardlink_to(outside)
    assert ask()["answer"]
    assert outside.read_text() == "keep this"
    assert not list(fake.home.rglob(".knowquarry-*"))


@pytest.mark.parametrize(
    "name",
    [
        antigravity.HOOKS_FILE,
        antigravity.HOOK_SCRIPT,
        antigravity.HOOK_LOG,
        ".gemini/config/config.json",
    ],
)
def test_a_pipe_never_blocks_the_check(fake, name):
    path = fake.home / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.mkfifo(path)
    # Without the check this would hang, so do it in a process that can be stopped.
    code = "from knowquarry import antigravity as a\nwith a.open_home(): pass"
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert done.returncode == 1 and "Nothing was sent" in done.stderr


def test_a_failed_replacement_leaves_the_old_file(tmp_path, monkeypatch):
    path = put(tmp_path, "file", "old")

    def fail(*_):
        raise OSError("disk")

    monkeypatch.setattr(antigravity.os, "replace", fail)
    with pytest.raises(OSError, match="disk"):
        antigravity._replace_private(path, b"new")
    assert [one.read_text() for one in tmp_path.iterdir()] == ["old"]


# What happens before the request


@pytest.mark.parametrize("what", ["call", "change"])
def test_a_tool_call_or_change_during_the_checks_sends_nothing(fake, monkeypatch, what):
    check = antigravity.check_login

    def and_touch_the_hook(*args, **kwargs):
        check(*args, **kwargs)
        name = antigravity.HOOK_LOG if what == "call" else antigravity.HOOK_SCRIPT
        (fake.home / name).write_text("tool call\n")

    monkeypatch.setattr(antigravity, "check_login", and_touch_the_hook)
    code = ErrorCode.TOOL_USE_DETECTED if what == "call" else ErrorCode.PROVIDER_ERROR
    refused(code, "during the checks. Nothing was sent.")
    assert fake.sent == []


def test_the_message_before_sending_says_one_thing(fake, monkeypatch):
    found = antigravity.failure(ErrorCode.TOOL_USE_DETECTED, "result rejected")
    monkeypatch.setattr(antigravity, "hook_failure", lambda home: found)
    with pytest.raises(RuntimeFailure) as caught:
        ask()
    text = str(caught.value)
    assert text.count("tool_use_detected") == 1 and "rejected" not in text


@pytest.mark.parametrize("kind", ["shared", "open to others"])
def test_credit_settings_that_are_already_off_are_made_private(fake, tmp_path, kind):
    name, keys = antigravity.CREDIT_SETTINGS[0]
    value = False
    for key in reversed(keys):
        value = {key: value}
    outside = put(tmp_path, "mine", json.dumps(value), mode=0o644)
    path = fake.home / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if kind == "shared":
        outside.chmod(0o600)
        path.hardlink_to(outside)
    else:
        outside.rename(path)
    with antigravity.open_home():
        found = path.lstat()
        assert (found.st_nlink, found.st_mode & 0o777) == (1, 0o600)
        assert json.loads(path.read_text()) == value


def test_a_run_waits_while_setup_checks_the_sign_in(fake, monkeypatch):
    monkeypatch.setattr(antigravity, "HOME_WAIT", 20)
    entered, leave = threading.Event(), threading.Event()

    def setup():
        with antigravity.open_home():
            entered.set()
            leave.wait(20)

    thread = threading.Thread(target=setup)
    thread.start()
    assert entered.wait(20)
    timer = threading.Timer(0.5, leave.set)
    timer.start()
    try:
        assert ask()["answer"]
    finally:
        leave.set()
        thread.join()


def test_waiting_for_setup_can_be_canceled(fake, monkeypatch):
    monkeypatch.setattr(antigravity, "HOME_WAIT", 60)
    cancel = threading.Event()
    cancel.set()
    with antigravity.open_home(), pytest.raises(RuntimeFailure) as caught:
        antigravity.call(OPTIONS, TASK, 20, RunDiagnostics(cancel=cancel))
    assert caught.value.code is ErrorCode.CANCELLED and fake.calls == []


def test_a_path_that_cannot_be_resolved_is_reported(fake, tmp_path, monkeypatch):
    (tmp_path / "loop").symlink_to("loop")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "loop"))
    refused(ErrorCode.AUTH_MISMATCH, "Nothing was sent")
    assert antigravity.detect()["login"] in {"unsafe_home", "signed_out"}
    assert antigravity.model_catalog() == {}
    with pytest.raises(RuntimeFailure):
        antigravity.sign_in()


# What `agy` leaves behind


@pytest.mark.parametrize(
    "what, code, text",
    [
        ("call", ErrorCode.TOOL_USE_DETECTED, "tried to use a tool"),
        ("token", ErrorCode.PROVIDER_ERROR, "read by others"),
        ("credits", ErrorCode.PROVIDER_ERROR, "turns paid credits on"),
    ],
)
def test_the_version_check_after_a_run_is_checked_too(
    fake, monkeypatch, what, code, text
):
    version = antigravity._version_string
    seen = []

    def and_leave_something(*args, **kwargs):
        found = version(*args, **kwargs)
        seen.append(found)
        if len(seen) == 2:
            if what == "call":
                (fake.home / antigravity.HOOK_LOG).write_text("tool call\n")
            elif what == "token":
                put(fake.home, ".gemini/oauth-token", "SECRET", 0o644)
            else:
                put(fake.home, *CREDITS_ON)
        return found

    monkeypatch.setattr(antigravity, "_version_string", and_leave_something)
    refused(code, text)
    assert len(seen) == 2 and len(fake.sent) == 1


CREDITS_ON = (".gemini/config/config.json", '{"userSettings": {"useAiCredits": true}}')


def test_credits_that_are_turned_on_during_the_checks_send_nothing(fake, monkeypatch):
    check = antigravity.check_login

    def and_turn_credits_on(*args, **kwargs):
        check(*args, **kwargs)
        put(fake.home, *CREDITS_ON)

    monkeypatch.setattr(antigravity, "check_login", and_turn_credits_on)
    refused(ErrorCode.AUTH_MISMATCH, "turns paid credits on")
    assert fake.sent == []


@pytest.mark.parametrize(
    "text, problem",
    [
        ("{}", ""),
        ('{"userSettings": {}}', ""),
        ('{"userSettings": {"useAiCredits": false}}', ""),
        (CREDITS_ON[1], "turns paid credits on"),
        ('{"userSettings": {"useAiCredits": "yes"}}', "turns paid credits on"),
        ('{"userSettings": {"useAiCredits": 0}}', "turns paid credits on"),
        ('{"userSettings": {"useAiCredits": null}}', ""),
        ('{"userSettings": null}', ""),
        ('{"userSettings": []}', "could not be read"),
        ("[]", "could not be read"),
        ("not json", "could not be read"),
    ],
)
def test_which_credit_settings_are_a_problem(tmp_path, text, problem):
    # Loose permissions alone are none: the next `open_home` repairs them.
    put(tmp_path, CREDITS_ON[0], text, 0o644)
    found = antigravity.credits_problem(tmp_path)
    assert problem in found and bool(found) == bool(problem)


def test_a_credit_setting_that_is_not_a_file_is_a_problem(tmp_path):
    put(tmp_path, "real", "{}")
    path = tmp_path / CREDITS_ON[0]
    path.parent.mkdir(parents=True)
    path.symlink_to(tmp_path / "real")
    assert "not a regular file" in antigravity.credits_problem(tmp_path)


def test_a_file_in_a_sign_in_folder_must_be_private(fake):
    put(fake.home, ".gemini/oauth-files/a.json", "SECRET", 0o644)
    refused(ErrorCode.AUTH_MISMATCH, "read by others")


def test_the_name_of_a_link_is_never_shown(fake):
    (fake.home / "private-name").symlink_to("/")
    problem = antigravity.home_problem(fake.home)
    assert "link to somewhere else" in problem and "private-name" not in problem


@pytest.mark.parametrize(
    "text", ['{"userSettings": {"useAiCredits": null}}', '{"userSettings": null}']
)
def test_an_unset_credit_setting_is_turned_off(fake, text):
    put(fake.home, CREDITS_ON[0], text)
    with antigravity.open_home() as home:
        settings = json.loads((home / CREDITS_ON[0]).read_text())
    assert settings["userSettings"]["useAiCredits"] is False


@pytest.mark.parametrize("change_after", ["the answer", "the version check"])
def test_an_agy_that_changes_at_the_end_is_noticed_and_not_started(
    fake, monkeypatch, change_after
):
    real_run, real_version = antigravity.run_process, antigravity._version_string
    checks = []

    def change():
        fake.unlock()
        with fake.path.open("a") as stream:
            stream.write("\n# changed\n")
        fake.lock()

    def run(*args, **kwargs):
        answer = real_run(*args, **kwargs)
        if change_after == "the answer":
            change()
        return answer

    def version(*args, **kwargs):
        found = real_version(*args, **kwargs)
        checks.append(found)
        if change_after == "the version check" and len(checks) == 2:
            change()
        return found

    monkeypatch.setattr(antigravity, "run_process", run)
    monkeypatch.setattr(antigravity, "_version_string", version)
    refused(ErrorCode.PROVIDER_ERROR, "changed during execution")
    assert len(checks) == (1 if change_after == "the answer" else 2)
