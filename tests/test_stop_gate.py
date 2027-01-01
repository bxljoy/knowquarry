"""The Claude Code `Stop` hook, .claude/hooks/test-gate.sh.

Each test uses a small Git repository of its own. Its `.venv/bin/python` is a stub that
records how it was called and fails on request, so no real check runs.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / ".claude" / "hooks" / "test-gate.sh"
STUB = """#!/bin/sh
here='{folder}'
[ "$1" = -c ] && {{ [ ! -e "$here/broken" ]; exit; }}
echo "$*" >> "$here/calls"
case "$*" in *"$(cat "$here/hang" 2>/dev/null || echo nothing-hangs)"*)
  echo started; sleep 30 & echo $! > "$here/child"; wait ;;
esac
case "$*" in *"$(cat "$here/fail" 2>/dev/null || echo nothing-fails)"*)
  i=0; while [ $i -lt 200 ]; do i=$((i+1)); echo "output line $i"; done; exit 1 ;;
esac
"""

pytestmark = pytest.mark.skipif(not shutil.which("jq"), reason="The gate needs jq")


class Repo:
    def __init__(self, folder):
        self.folder = folder
        self.root = folder / "repo"
        self.root.mkdir()
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(folder),
            "GIT_CONFIG_NOSYSTEM": "1",
            # Another folder, as after a switch to a worktree.
            "CLAUDE_PROJECT_DIR": str(folder),
        }
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.write(".gitignore", ".venv/\n")
        self.write("src/knowquarry/search.py", "one = 1\n")
        for name in listed_tests():
            self.write(f"tests/test_{name}.py", "")
        self.commit()
        self.git("switch", "-q", "-c", "work")
        self.install(self.root)

    def install(self, root):
        python = root / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(STUB.format(folder=self.folder))
        python.chmod(0o700)

    def git(self, *args):
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, check=True, capture_output=True
        )

    def write(self, name, text="changed\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "change")

    def fail(self, part="-m pytest"):
        (self.folder / "fail").write_text(part)

    def fix(self):
        (self.folder / "fail").unlink()

    def stop(self, active=False, session="s1", cwd=None):
        """End a turn. `active`: Claude is stopping again after the gate rejected it."""
        sent = {
            "session_id": session,
            "cwd": str(cwd or self.root),
            "stop_hook_active": active,
            "hook_event_name": "Stop",
        }
        return subprocess.run(
            [GATE],
            input=json.dumps(sent),
            env=self.env,
            cwd=self.folder,
            capture_output=True,
            text=True,
            check=False,
        )

    @property
    def calls(self):
        log = self.folder / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def tested(self):
        """The test files of the last pytest run, or None if there was none."""
        runs = [call for call in self.calls if "-m pytest" in call]
        return set(re.findall(r"tests/test_(\w+)\.py", runs[-1])) if runs else None


def sets():
    """The named test sets at the top of the gate."""
    found = dict(
        re.findall(r'^([A-Z0-9]+)="([a-z0-9_ ]+)"', GATE.read_text(), re.MULTILINE)
    )
    return {name: set(value.split()) for name, value in found.items()}


def listed_tests():
    return set().union(*sets().values())


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path.resolve())


def message(done):
    return json.loads(done.stdout)["systemMessage"]


def test_every_listed_test_file_exists():
    assert len(sets()) == 12
    missing = [n for n in listed_tests() if not (ROOT / f"tests/test_{n}.py").exists()]
    assert not missing


def test_the_hook_is_installed():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    [entry] = settings["hooks"]["Stop"]
    [hook] = entry["hooks"]
    assert hook["command"] == '"$CLAUDE_PROJECT_DIR"/.claude/hooks/test-gate.sh'
    assert hook["timeout"] == 60
    assert os.access(GATE, os.X_OK)


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/SPEC.md",
        "docs/images/a.svg",
        "research/draft.md",
        "evals/antigravity/README.md",
        ".github/workflows/local.yml",
        ".claude/skills/run-knowquarry/SKILL.md",
        ".DS_Store",
    ],
)
def test_docs_and_settings_run_nothing(repo, path):
    repo.write(path)
    done = repo.stop()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert repo.calls == []


def test_no_change_runs_nothing(repo):
    assert repo.stop().returncode == 0
    assert repo.calls == []


@pytest.mark.parametrize(
    ("path", "wanted"),
    [
        ("src/knowquarry/codex.py", "CORE ENGINE"),
        ("src/knowquarry/claude_plan.py", "CORE ENGINE"),
        ("src/knowquarry/youtube.py", "CORE YOUTUBE"),
        ("src/knowquarry/library_ui.py", "CORE LIBRARY"),
        ("src/knowquarry/batch.py", "CORE VIEWS"),
        ("src/knowquarry/ask_ui.py", "CORE ASK"),
        ("src/knowquarry/antigravity.py", "CORE ANTIGRAVITY"),
        ("src/knowquarry/ui.py", "UI"),
        ("src/knowquarry/search.py", "CORE BROAD"),
        ("src/knowquarry/a new file.py", "CORE BROAD"),
        ("evals/antigravity/stage0_harness.py", "CORE STAGE0"),
        # Not code by name, but the product or its tests read them.
        ("skills/deep-learning/SKILL.md", "CORE PROMPTS"),
        ("profiles/general.yaml", "CORE PROMPTS"),
        ("tests/data/runtime_golden.json", "CORE PROMPTS"),
        ("tests/fixtures/antigravity/a.json", "CORE ANTIGRAVITY"),
        ("evals/v1-codex/run-002/scores.json", "CORE BROAD"),
        ("pyproject.toml", "CORE BROAD"),
        (".github/scripts/release.py", "CORE"),
        ("examples/local-library.sh", "CORE"),
        (".claude/hooks/test-gate.sh", "GATE"),
        (".claude/settings.json", "GATE"),
    ],
)
def test_a_change_runs_its_route(repo, path, wanted):
    repo.write(path)
    assert repo.stop().returncode == 0
    assert repo.tested() == set().union(*(sets()[name] for name in wanted.split()))
    assert any("-m ruff check" in call for call in repo.calls)
    assert any("-m ruff format --check" in call for call in repo.calls)


def test_several_areas_run_the_broad_set(repo):
    repo.write("src/knowquarry/youtube.py")
    repo.write("src/knowquarry/ui.py")
    repo.stop()
    assert repo.tested() == sets()["CORE"] | sets()["BROAD"]


def test_a_driver_change_runs_the_driver(repo):
    repo.write(".claude/skills/run-knowquarry/driver.py")
    assert repo.stop().returncode == 0
    assert any(
        "driver.py --sandbox" in call and "search waiting" in call
        for call in repo.calls
    )
    assert repo.tested() is None


def test_an_edited_test_file_runs_itself_unless_it_is_slow(repo):
    repo.write("tests/test_tags.py")
    assert repo.stop().stdout == ""
    assert repo.tested() == sets()["CORE"] | {"tags"}
    repo.write("tests/test_antigravity.py")
    assert "tests/test_antigravity.py" in message(repo.stop())
    assert "antigravity" not in repo.tested()


def test_a_deleted_file_counts_and_is_not_passed_to_pytest(repo):
    (repo.root / "tests/test_tags.py").unlink()
    assert repo.stop().returncode == 0
    assert repo.tested() == sets()["CORE"]


def test_work_committed_during_the_turn_is_tested(repo):
    repo.write("src/knowquarry/search.py")
    repo.commit()
    repo.fail()
    assert repo.stop().returncode == 2


def test_commits_on_local_main_are_compared_with_origin(repo):
    repo.git("switch", "-q", "main")
    repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
    repo.write("src/knowquarry/search.py")
    repo.commit()
    repo.stop()
    assert repo.tested()


def test_a_failure_goes_to_claude_as_a_short_tail(repo):
    repo.write("src/knowquarry/search.py")
    repo.fail()
    done = repo.stop()
    assert (done.returncode, done.stdout) == (2, "")
    lines = done.stderr.splitlines()
    assert "retry 1 of 2" in lines[0]
    assert lines[-1] == "output line 200"
    assert len(lines) <= 62


def test_a_lint_failure_also_blocks_and_tests_still_run(repo):
    repo.write("src/knowquarry/search.py")
    repo.fail("-m ruff check")
    done = repo.stop()
    assert done.returncode == 2
    assert "ruff check failed" in done.stderr
    assert repo.tested()


def test_a_hung_check_is_stopped_and_sent_to_claude(repo):
    repo.write("src/knowquarry/search.py")
    (repo.folder / "hang").write_text("-m pytest")
    repo.env["KNOWQUARRY_TEST_GATE_LIMIT"] = "2"
    started = time.monotonic()
    done = repo.stop()
    assert time.monotonic() - started < 15
    assert done.returncode == 2
    lines = done.stderr.splitlines()
    assert "retry 1 of 2" in lines[0]
    assert lines[1:3] == ["== pytest failed", "started"]
    assert "more than 2 s" in lines[-1]
    child = (repo.folder / "child").read_text().strip()  # Started by the check.
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", child], capture_output=True, text=True, check=False
    ).stdout.strip()
    assert state == "" or state.startswith("Z")


def test_the_limit_is_shorter_than_the_hook_timeout():
    limit = re.search(r"^LIMIT=.*:-(\d+)}$", GATE.read_text(), re.MULTILINE)
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    assert int(limit[1]) <= settings["hooks"]["Stop"][0]["hooks"][0]["timeout"] - 5


def test_the_environment_check_does_not_import_the_product(tmp_path):
    [ready] = re.findall(r"^ready='(.*)'$", GATE.read_text(), re.MULTILINE)
    package = tmp_path / "knowquarry"
    package.mkdir()
    (package / "__init__.py").write_text("not python")
    subprocess.run([sys.executable, "-c", ready], cwd=tmp_path, check=True)


def test_two_retries_then_hand_back_even_when_each_fix_changes_files(repo):
    repo.fail()
    codes = []
    for number in range(3):
        repo.write("src/knowquarry/search.py", f"attempt = {number}\n")
        done = repo.stop(active=number > 0)
        codes.append(done.returncode)
    assert codes == [2, 2, 0]
    assert "STILL RED" in message(done)
    assert done.stderr == ""


def test_an_unchanged_red_state_uses_the_stored_output(repo):
    repo.write("src/knowquarry/search.py")
    repo.fail()
    first = repo.stop()
    before = repo.calls
    second = repo.stop(active=True)
    assert second.returncode == 2
    assert "retry 2 of 2" in second.stderr
    assert second.stderr.splitlines()[1:] == first.stderr.splitlines()[1:]
    third = repo.stop(active=True)
    assert third.returncode == 0
    assert "STILL RED" in message(third)
    assert repo.calls == before

    # Handed back: a later turn without changes is left alone.
    later = repo.stop()
    assert (later.returncode, later.stdout, later.stderr) == (0, "", "")
    assert repo.calls == before


def test_a_new_turn_gets_new_retries(repo):
    repo.fail()
    for number, active in enumerate((False, True, True, False)):
        repo.write("src/knowquarry/search.py", f"attempt = {number}\n")
        done = repo.stop(active=active)
    assert done.returncode == 2
    assert "retry 1 of 2" in done.stderr


def test_a_green_state_is_not_tested_again_until_something_changes(repo):
    repo.write("src/knowquarry/search.py")
    repo.write("src/knowquarry/new.py", "one\n")
    repo.stop()
    before = repo.calls
    assert before
    assert repo.stop().returncode == 0
    assert repo.calls == before
    repo.write("src/knowquarry/new.py", "two\n")  # Same name and status, new content.
    repo.stop()
    after = repo.calls
    assert len(after) == 2 * len(before)
    repo.git("add", "-A")  # Staging is a new state too.
    repo.stop()
    assert len(repo.calls) == 3 * len(before)
    repo.write("src/knowquarry/new.py", "three\n")
    repo.git("add", "-A")  # Everything is staged before and after.
    repo.stop()
    assert len(repo.calls) == 4 * len(before)


def test_a_fix_after_a_failure_passes(repo):
    repo.write("src/knowquarry/search.py")
    repo.fail()
    assert repo.stop().returncode == 2
    repo.fix()
    repo.write("src/knowquarry/search.py", "fixed = 1\n")
    assert repo.stop(active=True).returncode == 0


@pytest.mark.parametrize("problem", ["missing", "incomplete"])
def test_a_worktree_without_its_environment_is_skipped(repo, problem):
    if problem == "missing":
        shutil.rmtree(repo.root / ".venv")
    else:
        (repo.folder / "broken").touch()
    # An installer that would be noticed.
    tools = repo.folder / "tools"
    tools.mkdir()
    for name in ("uv", "pip"):
        (tools / name).write_text(f"#!/bin/sh\ntouch '{repo.folder}/installed'\n")
        (tools / name).chmod(0o700)
    repo.env["PATH"] = f"{tools}:{repo.env['PATH']}"
    repo.write("src/knowquarry/search.py")
    done = repo.stop()
    assert done.returncode == 0
    assert "skipped" in message(done)
    assert repo.calls == []
    assert not (repo.folder / "installed").exists()
    if problem == "incomplete":  # Tested as soon as the environment is there.
        (repo.folder / "broken").unlink()
        repo.stop()
        assert repo.tested()


def test_each_worktree_and_session_has_its_own_state(repo):
    repo.write("src/knowquarry/search.py")
    repo.stop()
    count = len(repo.calls)
    repo.stop(session="s2")
    assert len(repo.calls) == 2 * count

    other = repo.folder / "other"
    repo.git("worktree", "add", "-q", str(other), "-b", "other", "main")
    repo.install(other)
    assert repo.stop(cwd=other).returncode == 0
    assert len(repo.calls) == 2 * count  # Nothing changed there.
    (other / "src/knowquarry/ui.py").write_text("changed\n")
    repo.stop(cwd=other / "src")
    assert repo.tested() == sets()["UI"]
    assert (repo.root / ".git/claude-test-gate/s1/done").exists()
    assert (repo.root / ".git/worktrees/other/claude-test-gate/s1/done").exists()
    shown = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=other,
        env=repo.env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert shown.stdout == "?? src/knowquarry/ui.py\n"


@pytest.mark.parametrize("sent", ["", "not json", "{}", '{"cwd": "/nonexistent"}'])
def test_unusable_input_lets_the_turn_end(tmp_path, sent):
    done = subprocess.run(
        [GATE], input=sent, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0
