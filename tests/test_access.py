"""Folders that exist but can't be read are never taken for missing or empty ones.

Python 3.14 made `Path.exists()` and its relatives answer "no" when access is refused,
and `Path.glob()` finds nothing in a folder it may not read on any version.
"""

import json
import os
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_answers import library, packet, saved_id
from test_batch import bench, states
from test_library_filter import mixed, shown_line
from test_tags import library as open_library
from test_tags import run
from textual.widgets import Button, Static

from knowquarry import answers, archive, ask_ui, batch, collection, search, services
from knowquarry.archive import Failure, Unavailable
from knowquarry.ask_ui import SavedAnswers

__all__ = ["bench", "library", "mixed", "packet"]  # Fixtures.

LISTED = 0o600  # Names can be listed, but nothing inside can be reached.
MODES = pytest.mark.parametrize("mode", [0o000, LISTED])


@contextmanager
def refused(folder, mode=0o000):
    """Take away access to a folder for a moment."""
    folder.chmod(mode)
    try:
        if os.access(folder, os.X_OK):
            pytest.skip("This user can enter any folder.")
        yield
    finally:
        folder.chmod(0o700)


def explained(action, *args, **kwargs):
    """The action fails with a safe message instead of finding nothing."""
    with pytest.raises(Failure, match="Check access") as found:
        action(*args, **kwargs)
    assert "/" not in str(found.value)  # No path or system error.


def paused(bench, *names):
    """A batch stopped by a usage limit at its second transcript."""
    ids = bench.add(*names)
    bench.plan(**{names[1]: "quota"})
    bench.run(bench.review(ids))
    assert bench.saved().state is batch.BatchState.PAUSED
    return ids


def answer(root):
    folder = answers.folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    name = "20260101T000000Z-00000000"
    (folder / f"{name}.json").write_text("{}")
    return folder, name


# Reading folders.


def test_missing_empty_refused_malformed_and_unsafe_are_told_apart(tmp_path):
    folder = tmp_path.resolve() / "parent" / "folder"
    assert archive.entries(folder, "notes") == []  # Not even its parent exists.
    assert not archive.is_folder(folder, "notes")
    folder.mkdir(parents=True)
    assert archive.entries(folder, "notes") == []
    (folder / "b").touch()
    (folder / "a").touch()
    assert [entry.name for entry in archive.entries(folder, "notes")] == ["a", "b"]
    with refused(folder):
        explained(archive.entries, folder, "notes")
        assert archive.is_folder(folder, "notes")  # It is there all the same.
    with refused(folder.parent):
        explained(archive.entries, folder, "notes")
        explained(archive.is_folder, folder, "notes")
    with pytest.raises(Failure, match="not a folder") as found:
        archive.entries(folder / "a", "notes")
    assert not isinstance(found.value, Unavailable)
    assert not archive.is_folder(folder / "a", "notes")
    (folder / "loop").symlink_to(folder / "loop")
    explained(archive.entries, folder / "loop", "notes")
    (folder / "link").symlink_to(tmp_path)
    with pytest.raises(Failure, match="Unsafe"):
        archive.inside(folder, "link")


# The Library.


@pytest.mark.parametrize("name", ["sources", "sources/local"])
def test_refused_transcripts_are_not_an_empty_library(bench, name):
    bench.add("a")
    with refused(bench.root / name):
        explained(services.list_sources, bench.root)
        explained(services.unlisted_sources, bench.root, [])
    assert len(services.list_sources(bench.root)) == 1


def test_transcripts_that_can_be_counted_but_not_read_are_counted(bench):
    bench.add("a", "b")
    with refused(bench.root / "sources" / "local", LISTED):
        assert services.list_sources(bench.root) == []
        assert services.unlisted_sources(bench.root, []) == 2


@MODES
def test_refused_notes_are_not_missing_notes(bench, mode):
    ids = bench.add("a")
    bench.run(bench.review(ids))
    with refused(bench.root / "analyses", mode):
        explained(services.list_sources, bench.root)
        explained(services.source_notes, bench.root, ids[0])
        explained(batch.candidates, bench.root)


@pytest.mark.parametrize("name", ["sources", "analyses"])
def test_a_summary_says_what_could_not_be_read(bench, name):
    bench.run(bench.review(bench.add("a")))
    assert services.workspace_summary(bench.root).problem == ""
    with refused(bench.root / name):
        found = services.workspace_summary(bench.root)
        assert found.state == "knowquarry" and "Check access" in found.problem


def test_a_refused_workspace_is_not_a_new_one(bench):
    with refused(bench.base):
        assert services.workspace_summary(bench.root).state == "unusable"
        with pytest.raises(Failure, match="unavailable"):
            services.list_sources(bench.root)


@MODES
@pytest.mark.parametrize("scope", list(search.Scope))
def test_search_does_not_call_a_refused_folder_empty(bench, scope, mode):
    bench.run(bench.review(bench.add("apple")))
    index = search.Index(bench.root)
    name = "analyses" if scope is search.Scope.NOTES else "sources/local"
    assert index.search(scope, "apple").hits
    with refused(bench.root / name, mode):
        explained(index.search, scope, "apple")
    assert index.search(scope, "apple").hits
    index.close()


# Deleting.


@MODES
@pytest.mark.parametrize("name", ["analyses", "analyses/one"])
def test_nothing_is_deleted_while_its_notes_cannot_be_checked(bench, name, mode):
    ids = bench.add("a")
    bench.run(bench.review(ids))
    before = bench.snapshot("sources", "analyses")
    reviewed = services.preview_source_removal(bench.root, ids)
    assert len(reviewed[0].analyses) == 1
    with refused(bench.root / name.replace("one", ids[0][6:]), mode):
        explained(services.preview_source_removal, bench.root, ids)
        explained(services.remove_sources, bench.root, ids)
        explained(services.remove_sources, bench.root, ids, reviewed=reviewed)
    assert bench.snapshot("sources", "analyses") == before
    assert not (bench.root / ".trash").exists()


# Batches.


@pytest.mark.parametrize("name", [".knowquarry", ".knowquarry/batches"])
@MODES
def test_a_paused_batch_that_cannot_be_read_is_not_gone(bench, name, mode):
    ids = paused(bench, "a", "b", "c")
    held, extra = bench.saved(), bench.add("d")
    calls = bench.calls
    again, fresh = bench.again(retry=True), bench.review(extra)
    with refused(bench.root / name, mode):
        explained(batch.saved, bench.root)
        explained(batch.discard, bench.root, held)
        explained(bench.run, fresh)  # No second batch next to the hidden one.
        explained(bench.run, again)
    assert bench.calls == calls and bench.saved() == held
    bench.plan()
    done = bench.run(bench.again(retry=True))
    assert states(done) == ["completed"] * 3
    assert bench.calls == calls + ["b", "c"] and len(ids) == 3


def test_one_refused_batch_file_stops_new_batches_and_a_damaged_one_does_not(bench):
    paused(bench, "a", "b")
    (file,) = bench.files()
    fresh, calls = bench.review(bench.add("c")), bench.calls
    file.chmod(0o000)
    if os.access(file, os.R_OK):
        pytest.skip("This user can read any file.")
    explained(batch.saved, bench.root)
    explained(bench.run, fresh)
    assert bench.calls == calls
    file.chmod(0o600)
    file.write_text("{")
    assert batch.saved(bench.root) == batch.Saved(unreadable=1)
    assert states(bench.run(fresh)) == ["completed"]


@MODES
@pytest.mark.parametrize("name", ["analyses", "analyses/one", "analyses/one/note"])
@pytest.mark.parametrize("model", ["codex-test", "other"])
@pytest.mark.parametrize("policy", list(batch.Policy))
def test_a_transcript_whose_notes_cannot_be_read_is_not_sent_again(
    bench, name, mode, model, policy
):
    ids = bench.add("a")
    note = bench.run(bench.review(ids)).items[0].key
    place = bench.root / name.replace("one", ids[0][6:]).replace("note", note)
    settings = replace(bench.settings, model=model)
    with refused(place, mode):
        (found,) = batch.review(bench.root, ids, settings, policy).items
        assert (found.outcome, found.code) == ("excluded", "no_access")
    assert bench.calls == ["a"]


@pytest.mark.parametrize("name", ["analyses/one", "analyses/one/note"])
@pytest.mark.parametrize("empty_folder", [False, True])
def test_something_else_in_the_place_of_a_note_sends_nothing(bench, name, empty_folder):
    ids = bench.add("a")
    note = bench.review(ids).items[0].key
    place = bench.root / name.replace("one", ids[0][6:]).replace("note", note)
    place.parent.mkdir(parents=True, exist_ok=True)
    if empty_folder:
        place.mkdir()
    else:
        place.write_text("")
    expected = "send" if empty_folder and name == "analyses/one" else "excluded"
    assert bench.review(ids).items[0].outcome == expected
    if expected == "excluded":
        assert bench.review(ids).items[0].code == "note_damaged"
        with pytest.raises((Failure, OSError)):
            services.analyze_source(bench.root, bench.settings.request(ids[0]))
        assert bench.calls == []


@MODES
def test_the_analysis_itself_never_repeats_work_it_cannot_see(bench, mode):
    ids = bench.add("a")
    bench.run(bench.review(ids))
    for folder in (bench.root / "analyses", bench.root / "analyses" / ids[0][6:]):
        with refused(folder, mode), pytest.raises((Failure, OSError)):
            services.analyze_source(bench.root, bench.settings.request(ids[0]))
    assert bench.calls == ["a"]


@MODES
@pytest.mark.parametrize("name", ["analyses", "sources/local"])
def test_a_batch_pauses_when_access_is_lost_and_continues_later(bench, name, mode):
    first = bench.add("z")
    bench.run(bench.review(first))
    ids = bench.add("a", "b", "c")
    reviewed, folder = bench.review(ids), bench.root / name

    def progress(found):
        if states(found)[0] == "completed":
            folder.chmod(mode)

    try:
        result = bench.run(reviewed, progress=progress)
        if os.access(folder, os.X_OK):
            pytest.skip("This user can enter any folder.")
    finally:
        folder.chmod(0o700)
    assert (result.state, result.code) == (batch.BatchState.PAUSED, "workspace")
    assert states(result) == ["completed", "pending", "pending"]
    assert bench.calls == ["z", "a"]
    assert states(bench.run(bench.again())) == ["completed"] * 3
    assert bench.calls == ["z", "a", "b", "c"]


# Saved answers.


@pytest.mark.parametrize("name", [".knowquarry", ".knowquarry/answers"])
@MODES
def test_saved_answers_that_cannot_be_read_are_not_gone(bench, name, mode):
    folder, answer_id = answer(bench.root)
    with pytest.raises(Failure, match="no longer exists"):
        answers.read(bench.root, answer_id.replace("2026", "2025"))
    with refused(bench.root / name, mode):
        explained(answers.read, bench.root, answer_id)
        if name.endswith("answers") and mode == LISTED:
            assert answers.recent(bench.root) == ((), 1)
        else:
            explained(answers.recent, bench.root)
    assert answers.recent(bench.root) == ((), 1) and folder.is_dir()


@pytest.mark.parametrize("name", ["analyses", "sources/local"])
@MODES
def test_a_cited_passage_that_cannot_be_read_is_not_gone(library, packet, name, mode):
    root = library[0]
    saved = answers.read(root, saved_id(root, packet))
    before = answers.freshness(root, saved.packet)
    assert set(before.values()) == {answers.Freshness.CURRENT}
    with refused(root / name, mode):
        # Reading a note needs its transcript's details too.
        found = answers.freshness(root, answers.read(root, saved.id).packet)
        hidden = {i.id for i in packet.items if name != "analyses" or i.from_note}
        assert hidden
        assert {i for i, f in found.items() if f == "unreadable"} == hidden
        assert answers.Freshness.MISSING not in found.values()
    assert answers.freshness(root, saved.packet) == before


# Collecting subtitles.


@pytest.mark.parametrize("name", ["sources", "sources/local", "sources/local/one"])
@MODES
def test_collection_does_not_fetch_again_what_it_cannot_see(bench, name, mode):
    ids = bench.add("a")
    assert set(collection._archives(bench.root)[0]) == set(ids)
    with refused(bench.root / name.replace("one", ids[0][6:]), mode):
        explained(collection._archives, bench.root)


# What the screens say.


def text(app, name):
    return str(app.screen.query_one(name, Static).content)


def test_the_library_explains_a_refusal_and_recovers(mixed):
    root, location, _ = mixed

    async def steps(app, pilot):
        screen = await open_library(app, pilot)
        local = root / "sources" / "local"
        for mode, line in ((0o000, "Check access"), (LISTED, "Check access")):
            with refused(local, mode):
                screen.refresh_sources()
                await pilot.pause()
                said = text(app, "#library-status")
                assert line in said and "No transcripts yet" not in said
                assert screen.sources == []
        assert "unreadable, not listed" in shown_line(app)
        with refused(local):
            screen.refresh_sources()
            await pilot.pause()
            assert "unreadable, not listed" not in shown_line(app)  # Not a stale count.
        screen.refresh_sources()
        await pilot.pause()
        assert len(screen.sources) == 7

    run(location, steps)


def test_saved_answers_on_screen_are_not_none_when_they_cannot_be_read(mixed):
    root, location, _ = mixed
    folder, _ = answer(root)

    async def steps(app, pilot):
        await app.push_screen(SavedAnswers(root))
        # Opening the screen starts a load. A second one would cancel it, which fails the wait.
        await app.workers.wait_for_complete()
        await pilot.pause()
        for mode, line in ((0o000, "Check access"), (LISTED, "1 could not be read")):
            with refused(folder, mode):
                app.screen.load()
                await app.workers.wait_for_complete()
                await pilot.pause()
                said = text(app, "#saved-status")
                assert line in said and "No saved answers yet" not in said

    run(location, steps)


def test_a_cited_passage_without_access_is_not_opened(library, packet):
    said = []
    screen = SimpleNamespace(status=said.append)
    state = answers.Freshness.UNREADABLE
    item = packet.items[0]
    assert ask_ui._open_item(screen, library[0], item, state) is False
    assert "can't be read now" in said[0]
    assert ask_ui.CiteChip(item.id, state).label_text == f"[{item.id} · unreadable]"


def test_the_dashboard_survives_and_explains_a_refusal(mixed):
    root, location, _ = mixed

    async def steps(app, pilot):
        await pilot.pause()
        for name in ("sources", "analyses"):
            with refused(root / name):
                app.screen.refresh_summary()
                await pilot.pause()
                assert "Check access" in text(app, "#counts")
        (root / ".knowquarry" / "batches").mkdir(parents=True, exist_ok=True)
        with refused(root / ".knowquarry" / "batches"):
            app.screen.refresh_summary()
            await pilot.pause()
            assert "could not be read" in text(app, "#dashboard-batch-status")
        app.screen.refresh_summary()
        await pilot.pause()
        assert "source" in text(app, "#counts") and app.screen.query(Button)

    run(location, steps)


# Nothing about a normal workspace changes.


def test_a_normal_workspace_reads_as_before(bench):
    assert services.list_sources(bench.root) == []
    assert services.unlisted_sources(bench.root, []) == 0
    assert services.recent_notes(bench.root) == []
    assert batch.saved(bench.root) == batch.Saved()
    assert answers.recent(bench.root) == ((), 0)
    assert collection._archives(bench.root)[0] == {}
    ids = bench.add("a")
    (bench.root / "sources" / "local" / ".DS_Store").touch()
    bench.run(bench.review(ids))
    (bench.root / "analyses" / ".DS_Store").touch()
    before = bench.snapshot(".")
    assert services.list_sources(bench.root)[0].note is not None
    assert services.unlisted_sources(bench.root, services.list_sources(bench.root)) == 0
    assert set(collection._archives(bench.root)[0]) == set(ids)
    assert batch.saved(bench.root) == batch.Saved()
    assert bench.review(ids).items[0].outcome == "cached"
    assert bench.snapshot(".") == before
    (file,) = bench.files()
    assert json.loads(file.read_bytes())["version"] == 1
