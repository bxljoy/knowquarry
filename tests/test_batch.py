"""Offline tests of batch analysis, with a fake Codex CLI as the provider."""

import fcntl
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace

import pytest

from knowquarry import archive, batch, resources, search, services
from knowquarry.archive import Failure
from knowquarry.batch import BatchState, ItemState

FAKE = """#!{python}
import json, os, subprocess, sys, time
from pathlib import Path
base = Path({base!r})
args = sys.argv[1:]
if args == ["--version"]:
    print("codex-cli 9.9.9"); sys.exit()
if args[:2] == ["login", "status"]:
    if (base / "signed-out").exists():
        print("Not logged in", file=sys.stderr); sys.exit(1)
    print("Logged in using ChatGPT"); sys.exit()
data = json.loads(sys.stdin.read())
name = data["segments"][0]["text"]
active = base / "active"
overlap = active.exists()
active.touch()
with (base / "calls").open("a") as log:
    log.write(json.dumps({{"name": name, "overlap": overlap, "argv": args}}) + "\\n")
plan = json.loads((base / "plan").read_text()) if (base / "plan").exists() else {{}}
does = plan.get(name, "good")
def emit(event):
    print(json.dumps(event), flush=True)
if does == "hang":
    code = "import sys,time;from pathlib import Path;time.sleep(1);Path(sys.argv[1]).touch()"
    subprocess.Popen([sys.executable, "-c", code, str(base / "survived")])
    time.sleep(30)
while does == "wait" and not (base / "go").exists():
    time.sleep(0.02)
active.unlink()
if does == "quota":
    emit({{"type": "turn.failed", "error": {{"message": "You've hit your usage limit."}}}}); sys.exit(1)
if does == "crash":
    sys.exit(3)
if does == "provider":
    emit({{"type": "error", "message": "Internal service error"}})
if does == "tool":
    emit({{"type": "item.completed", "item": {{"type": "web_search"}}}})
refs = ["s9999"] if does == "bad-citation" else ["s0001"]
items = [{{"section": "Walkthrough", "kind": "source_claim", "text": "About " + name,
          "refs": refs, "span": ["s0001", "s0001"]}}]
result = {{"schema_version": 1, "source_id": data["source_id"], "items": items}}
if does != "empty":
    Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(result))
emit({{"type": "turn.completed", "usage": {{"input_tokens": 100, "output_tokens": 10}}}})
"""


class Bench:
    def __init__(self, base):
        self.base = base
        self.root = base / "ws"
        self.root.mkdir()
        self.settings = batch.Settings(
            "codex", "codex-test", None, "general", "source", 20
        )

    def add(self, *names):
        ids = []
        for name in names:
            path = self.base / f"{name}.txt"
            path.write_text(name)
            ids.append(
                services.import_file(
                    self.root, services.ImportRequest(path, title=f"Title {name}")
                )
            )
        return ids

    def plan(self, **does):
        (self.base / "plan").write_text(json.dumps(does))

    @property
    def calls(self):
        log = self.base / "calls"
        rows = log.read_text().splitlines() if log.exists() else []
        calls = [json.loads(row) for row in rows]
        assert not any(call["overlap"] for call in calls), "never in parallel"
        return [call["name"] for call in calls]

    def review(self, ids):
        return batch.review(self.root, ids, self.settings)

    def run(self, reviewed, **kwargs):
        return batch.run(self.root, reviewed, authorized=True, **kwargs)

    def saved(self):
        return batch.saved(self.root).batch

    def again(self, **kwargs):
        return batch.review_again(self.root, self.saved(), **kwargs)

    def files(self):
        return list((self.root / ".knowquarry" / "batches").glob("*"))

    def snapshot(self, *folders):
        return {
            path.relative_to(self.root): path.read_bytes()
            for folder in folders
            for path in (self.root / folder).rglob("*")
            if path.is_file()
        }


def states(result):
    return [str(item.state) for item in result.items]


@pytest.fixture
def bench(tmp_path, monkeypatch):
    tmp_path = tmp_path.resolve()
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "codex"
    fake.write_text(FAKE.format(python=sys.executable, base=str(tmp_path)))
    fake.chmod(0o700)
    monkeypatch.setenv("PATH", str(binaries))  # Never a real provider CLI.
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    return Bench(tmp_path)


def test_review_describes_the_batch_and_sends_nothing(bench, monkeypatch):
    good, cached, damaged, missing = bench.add("a", "b", "d", "e")
    bench.run(bench.review([cached]))
    before = bench.snapshot(".")
    segments = bench.root / "sources" / "local" / damaged[6:] / "original.txt"
    segments.chmod(0o600)
    segments.write_text("changed")
    gone = bench.root / "sources" / "local" / missing[6:]
    gone.rename(bench.base / "elsewhere")
    big = bench.base / "big.txt"
    big.write_text("word " * 110_000)
    large = services.import_file(bench.root, services.ImportRequest(big, title="Big"))

    found = bench.review([good, cached, large, damaged, missing, good])
    assert [(i.outcome, i.code) for i in found.items] == [
        ("send", None),
        ("cached", None),
        ("excluded", "too_large"),
        ("excluded", "unavailable"),
        ("excluded", "unavailable"),
    ]
    assert [i.title for i in found.items[:4]] == [
        "Title a",
        "Title b",
        "Big",
        "Title d",
    ]
    assert [i.source_id for i in found.send] == [good]
    assert bench.calls == ["b"]
    changed = {
        path
        for path, raw in bench.snapshot(".").items()
        if before.get(path) != raw and large[6:] not in str(path)
    }
    assert changed == {segments.relative_to(bench.root)}


def test_review_limits_the_selection_and_checks_settings(bench):
    ids = bench.add(*(f"t{i}" for i in range(21)))
    assert len(bench.review(ids[:20]).send) == 20
    for chosen, message in ((ids, "at most 20"), ([], "at least one")):
        with pytest.raises(Failure, match=message):
            bench.review(chosen)
    for change in ({"provider": "mock"}, {"model": "bad model"}, {"timeout": 0}):
        with pytest.raises(Failure):
            batch.review(bench.root, ids[:1], replace(bench.settings, **change))
    with pytest.raises(Failure, match="no longer runs Claude Code"):
        batch.review(
            bench.root, ids[:1], replace(bench.settings, provider="claude-code")
        )


def test_nothing_runs_without_authorization(bench):
    reviewed = bench.review(bench.add("a"))
    with pytest.raises(Failure, match="confirm"):
        batch.run(bench.root, reviewed, authorized=False)
    assert bench.calls == [] and bench.files() == []


def test_runs_only_the_reviewed_transcripts_in_order(bench):
    ids = bench.add("c", "a", "b", "extra")
    seen = []
    result = bench.run(bench.review(ids[:3]), progress=lambda b: seen.append(states(b)))
    assert result.state is BatchState.COMPLETED and bench.calls == ["c", "a", "b"]
    assert seen[0] == ["pending"] * 3
    assert ["completed", "running", "pending"] in seen
    assert seen[-1] == ["completed"] * 3
    assert bench.saved() is None  # Finished, so nothing to continue.
    # The notes are ordinary single analyses: valid, readable and reusable as such.
    for sid in ids[:3]:
        request = bench.settings.request(sid)
        assert services.analyze_source(bench.root, request).runtime == "codex"
    assert len(bench.calls) == 3
    index = search.Index(bench.root)
    assert len(index.search(search.Scope.NOTES, "about").hits) == 3
    index.close()


def test_saved_file_is_private_and_holds_no_content(bench):
    bench.run(bench.review(bench.add("secretword")))
    (path,) = bench.files()
    assert path.stat().st_mode & 0o077 == 0
    text = path.read_text()
    assert "secretword" not in text and "Title" not in text
    assert len(json.loads(text)["confirmations"]) == 1


def test_existing_notes_are_reused_without_a_call(bench):
    ids = bench.add("a", "b", "c")
    services.analyze_source(bench.root, bench.settings.request(ids[1]))
    before = bench.snapshot("analyses")
    result = bench.run(bench.review(ids))
    assert states(result) == ["completed", "cached", "completed"]
    assert bench.calls == ["b", "a", "c"]
    assert before.items() <= bench.snapshot("analyses").items()
    with pytest.raises(Failure, match="Nothing"):
        bench.run(bench.review(ids))
    other = replace(bench.settings, output_language="de")
    assert not batch.review(bench.root, ids, other).send
    again = batch.review(bench.root, ids, other, batch.Policy.CURRENT)
    assert len(again.send) == 3 and all(item.noted for item in again.send)


def test_note_saved_after_the_review_is_reused(bench):
    ids = bench.add("a", "b")
    reviewed = bench.review(ids)
    services.analyze_source(bench.root, bench.settings.request(ids[1]))
    assert states(bench.run(reviewed)) == ["completed", "cached"]
    assert bench.calls == ["b", "a"]


@pytest.mark.parametrize("does", ["bad-citation", "empty", "tool"])
def test_one_unusable_result_does_not_stop_the_batch(bench, does):
    ids = bench.add("a", "b", "c")
    bench.plan(a=does)
    result = bench.run(bench.review(ids))
    assert states(result) == ["failed", "completed", "completed"]
    assert result.state is BatchState.COMPLETED and result.items[0].reason
    assert not (bench.root / "analyses" / ids[0][6:]).exists()
    assert bench.calls == ["a", "b", "c"]  # No retry.


def test_two_unusable_results_in_a_row_stop_the_batch(bench):
    ids = bench.add("a", "b", "c", "d", "e")
    bench.plan(a="empty", c="bad-citation", d="tool")
    result = bench.run(bench.review(ids))
    assert states(result) == ["failed", "completed", "failed", "failed", "pending"]
    assert result.state is BatchState.PAUSED and result.code == "repeated"
    assert bench.calls == ["a", "b", "c", "d"]


@pytest.mark.parametrize(
    ("does", "code"),
    [
        ("quota", "quota_exhausted"),
        ("crash", "process_failed"),
        ("provider", "provider_error"),
    ],
)
def test_provider_failures_stop_at_once(bench, does, code):
    ids = bench.add("a", "b", "c")
    bench.plan(b=does)
    result = bench.run(bench.review(ids))
    assert states(result) == ["completed", "failed", "pending"]
    assert result.state is BatchState.PAUSED and result.code == code
    assert bench.calls == ["a", "b"]
    assert bench.saved().reason == batch.REASONS[code]


def test_a_timeout_stops_the_batch(bench):
    bench.settings = replace(bench.settings, timeout=0.6)
    ids = bench.add("a", "b")
    bench.plan(a="hang")
    result = bench.run(bench.review(ids))
    assert states(result) == ["failed", "pending"] and result.code == "timeout"


def test_problems_before_sending_leave_the_transcript_pending(bench, monkeypatch):
    ids = bench.add("a", "b")
    reviewed = bench.review(ids)
    (bench.base / "signed-out").touch()
    result = bench.run(reviewed)
    assert states(result) == ["pending", "pending"] and result.code == "auth_mismatch"
    (bench.base / "signed-out").unlink()
    with (bench.root / ".runtime.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert bench.run(bench.again()).code == "busy"
    monkeypatch.setenv("PATH", "/nowhere")
    assert bench.run(bench.again()).code == "executable_missing"
    assert bench.calls == []
    monkeypatch.setenv("PATH", str(bench.base / "bin"))
    assert states(bench.run(bench.again())) == ["completed", "completed"]


def test_transcripts_that_disappear_are_skipped(bench):
    ids = bench.add("a", "b", "c")
    reviewed = bench.review(ids)
    folder = bench.root / "sources" / "local" / ids[1][6:]
    folder.rename(bench.base / "away")
    result = bench.run(reviewed)
    assert states(result) == ["completed", "skipped", "completed"]
    assert bench.calls == ["a", "c"]


def test_a_problem_in_knowquarry_is_not_blamed_on_the_transcripts(bench, monkeypatch):
    ids = bench.add("a", "b")
    reviewed = bench.review(ids)
    monkeypatch.setattr(resources, "skill_dir", lambda: bench.base / "nowhere")
    with pytest.raises(Failure, match="prepare"):
        bench.review(ids)
    result = bench.run(reviewed)
    assert states(result) == ["pending"] * 2 and result.code == "unprepared"


def test_stopping_after_the_current_transcript(bench):
    ids = bench.add("a", "b", "c")
    control = batch.Control()

    def stop_on_first(current):
        if current.items[0].state is ItemState.RUNNING:
            control.after_current()

    result = bench.run(bench.review(ids), control=control, progress=stop_on_first)
    assert states(result) == ["completed", "pending", "pending"]
    assert result.state is BatchState.PAUSED and result.code == "user"
    # Continuing sends the rest only, after a new review.
    again = bench.again()
    assert [i.source_id for i in again.send] == ids[1:]
    assert bench.calls == ["a"]
    done = bench.run(again)
    assert states(done) == ["completed"] * 3 and bench.calls == ["a", "b", "c"]
    assert len(done.confirmations) == 2 and done.id == result.id


def test_stopping_now_ends_the_running_call(bench):
    ids = bench.add("a", "b", "c")
    bench.plan(b="hang")
    control = batch.Control()
    log = bench.base / "calls"

    def stop_when_sent():
        while not log.exists() or '"b"' not in log.read_text():
            time.sleep(0.02)
        control.now()

    watcher = threading.Thread(target=stop_when_sent)
    watcher.start()
    started = time.monotonic()
    result = bench.run(bench.review(ids), control=control)
    watcher.join()
    assert time.monotonic() - started < 10
    assert states(result) == ["completed", "canceled", "pending"]
    assert "Usage may have been counted" in result.items[1].reason
    time.sleep(1.2)
    assert not (bench.base / "survived").exists()  # Its child processes ended too.
    assert not (bench.root / "analyses" / ids[1][6:]).exists()
    (bench.base / "active").unlink()  # The killed fake could not clean up.

    # The stopped transcript is only sent again when asked for.
    bench.plan()
    assert [i.source_id for i in bench.again().send] == ids[2:]
    both = bench.again(retry=True)
    assert [i.source_id for i in both.send] == ids[1:]
    assert states(bench.run(both)) == ["completed"] * 3


def test_stop_requested_before_the_start_sends_nothing(bench):
    control = batch.Control()
    control.now()
    result = bench.run(bench.review(bench.add("a")), control=control)
    assert states(result) == ["pending"] and bench.calls == []


CRASH = """
import os, sys
from pathlib import Path
from knowquarry import batch
root, when, ids = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
settings = batch.Settings("codex", "codex-test", None, "general", "source", 20)
real = batch.analysis.analyze
def analyze(root, request):
    if when == "before":
        os._exit(9)
    real(root, request)
    os._exit(9)
batch.analysis.analyze = analyze
batch.run(root, batch.review(root, ids, settings), authorized=True)
"""


@pytest.mark.parametrize("when", ["before", "after"])
def test_crash_is_settled_without_a_duplicate_call(bench, when):
    ids = bench.add("a", "b")
    died = subprocess.run(
        [sys.executable, "-c", CRASH, bench.root, when, *ids],
        env=dict(os.environ),
        check=False,
    )
    assert died.returncode == 9
    calls = len(bench.calls)
    found = bench.saved()
    assert found.state is BatchState.PAUSED and found.code == "closed"
    assert len(bench.calls) == calls  # Looking never resumes anything.
    if when == "after":  # Its note was saved, but the progress was not.
        assert states(found) == ["completed", "pending"]
        assert states(bench.run(bench.again())) == ["completed"] * 2
        assert bench.calls == ["a", "b"]
    else:
        assert states(found) == ["failed", "pending"]
        assert found.items[0].code == "interrupted"
        assert [i.source_id for i in bench.again().send] == ids[1:]


def test_a_batch_running_elsewhere_is_left_alone(bench):
    ids = bench.add("a", "b")
    seen = []

    def look(current):
        if current.items[0].state is ItemState.RUNNING:
            seen.append(batch.saved(bench.root))
            with pytest.raises(Failure, match="already running"):
                bench.run(bench.review(ids))

    result = bench.run(bench.review(ids), progress=look)
    assert seen[0].elsewhere and states(result) == ["completed"] * 2
    assert bench.calls == ["a", "b"]


def test_only_one_unfinished_batch_and_stale_reviews_are_refused(bench):
    ids = bench.add("a", "b", "c")
    bench.plan(a="quota")
    bench.run(bench.review(ids[:2]))
    with pytest.raises(Failure, match="Continue or discard"):
        bench.run(bench.review(ids[2:]))
    stale = bench.again()
    bench.plan(b="quota")
    bench.run(bench.again())
    with pytest.raises(Failure, match="changed"):
        bench.run(stale)
    assert bench.calls == ["a", "b"]
    batch.discard(bench.root, bench.saved())
    assert bench.saved() is None
    assert states(bench.run(bench.review(ids[2:]))) == ["completed"]


def test_discarding_keeps_notes(bench):
    ids = bench.add("a", "b", "c")
    bench.plan(b="quota")
    bench.run(bench.review(ids))
    notes = bench.snapshot("analyses")
    result = batch.discard(bench.root, bench.saved())
    assert states(result) == ["completed", "failed", "canceled"]
    assert result.state is BatchState.CANCELED and bench.snapshot("analyses") == notes


def test_continuing_reuses_notes_made_meanwhile(bench):
    ids = bench.add("a", "b")
    bench.plan(a="quota")
    bench.run(bench.review(ids))
    bench.plan()
    for sid in ids:
        services.analyze_source(bench.root, bench.settings.request(sid))
    again = bench.again()
    assert not again.send and len(again.cached) == 2
    result = bench.run(again)
    assert result.state is BatchState.COMPLETED and states(result) == ["cached"] * 2
    assert bench.calls == ["a", "a", "b"]


def test_nothing_is_sent_if_progress_cannot_be_saved(bench, monkeypatch):
    ids = bench.add("a", "b")
    real = batch._save

    def full_disk(root, current):
        if current.current:
            raise OSError("No space left on device")
        real(root, current)

    monkeypatch.setattr(batch, "_save", full_disk)
    result = bench.run(bench.review(ids))
    assert result.state is BatchState.PAUSED and result.code == "workspace"
    assert bench.calls == []


def test_note_is_recorded_even_if_saving_progress_fails_later(bench, monkeypatch):
    ids = bench.add("a", "b")
    real = batch._save

    def full_disk(root, current):
        if current.items[0].state is ItemState.COMPLETED:
            raise OSError("No space left on device")
        real(root, current)

    with monkeypatch.context() as patch:
        patch.setattr(batch, "_save", full_disk)
        assert bench.run(bench.review(ids)).code == "workspace"
    assert states(bench.saved()) == ["completed", "pending"]
    assert bench.calls == ["a"]


def test_unreadable_batch_files_are_reported_and_left_alone(bench):
    ids = bench.add("a")
    folder = bench.root / ".knowquarry" / "batches"
    folder.mkdir(parents=True)
    newer = folder / "20990101T000000-00000000.json"
    newer.write_text('{"version": 99}')
    (folder / "draft-left-behind").write_text("partial")
    found = batch.saved(bench.root)
    assert found.batch is None and found.unreadable == 1
    assert states(bench.run(bench.review(ids))) == ["completed"]
    assert newer.read_text() == '{"version": 99}'


def test_looking_at_a_workspace_without_batches_changes_nothing(bench):
    bench.add("a")
    before = bench.snapshot(".")
    assert batch.saved(bench.root) == batch.Saved()
    assert batch.past_usage(bench.root, "codex") is None
    assert bench.snapshot(".") == before and not bench.files()


def test_candidates_and_past_usage(bench):
    ids = bench.add("a", "b", "c")
    bench.run(bench.review(ids[:1]))
    services.analyze_source(  # An offline preview is not an analysis.
        bench.root, services.AnalysisRequest(ids[1], "general", 20)
    )
    found = {c.source.source_id: c.analyzed for c in batch.candidates(bench.root)}
    assert found == {ids[0]: True, ids[1]: False, ids[2]: False}
    usage = batch.past_usage(bench.root, "codex")
    assert usage.runs == 1 and usage.input_tokens == 100


def test_analysis_identity_is_unchanged(bench):
    """Rebuilds the identity by hand: a different key would strand existing notes."""
    (sid,) = bench.add("a")
    meta, rows = archive.load(bench.root, sid)
    skill = "\n".join(
        (resources.skill_dir() / name).read_text()
        for name in ("SKILL.md", "contract.md")
    )
    profile = json.loads((resources.profiles_dir() / "general.yaml").read_bytes())
    request = {
        "source_id": sid,
        "source": {"language": None, "caption_type": "unknown"},
        "segments": rows,
        "profile": profile,
        "skill": skill,
    }
    manifest = {
        "runtime": "codex",
        "source_id": sid,
        "profile": profile,
        "skill_sha256": archive.digest(skill.encode()),
        "request_sha256": archive.digest(archive.encode(request)),
        "model": "codex-test",
        "normalization_version": 1,
        "renderer_version": 1,
        "response_sha256": None,
        # The hash of codex.py in v0.2.0 to v0.3.0.
        "worker_sha256": "beb85c3cbbf8885f9119a07c1bc4e16907d6e88adfb1ef7ddcf21b56ffa594b2",
        "metadata_sha256": archive.digest(archive.encode(meta)),
        "auth_mode": "chatgpt",
        "max_budget_usd": None,
    }
    expected = archive.digest(archive.encode(manifest))
    assert bench.review([sid]).items[0].key == expected
    note = services.analyze_source(bench.root, bench.settings.request(sid)).path
    assert note.parent.name == expected
