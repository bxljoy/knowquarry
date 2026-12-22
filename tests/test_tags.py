"""Personal tags and their file (XIA-103). Offline: no AI, no network."""

import asyncio
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace

import pytest
from test_batch import bench
from test_library_filter import choose, files, mixed, rows, shown_line, store, video
from test_ui import drive, never, probes
from textual.widgets import Button, DataTable, Input, OptionList, Select, Static

from knowquarry import config, runtime, search, services, tags
from knowquarry.archive import Failure
from knowquarry.batch_ui import Ask
from knowquarry.library_filter import ALL, LibraryFilter, tag_counts, tag_options
from knowquarry.library_filter_ui import FilterLibrary
from knowquarry.library_ui import NO_MATCH, LibraryScreen
from knowquarry.tags_ui import EditTags, ManageTags, TagChoice
from knowquarry.ui import KnowQuarryApp

__all__ = ["bench", "mixed"]  # Fixtures.


@pytest.fixture
def root(tmp_path):
    """Video v in two languages, video w, and one local import."""
    root = (tmp_path / "ws").resolve()
    root.mkdir()
    store(root, "v-en", language="en", video=video("v"))
    store(root, "v-fr", language="fr", video=video("v"))
    store(root, "w", language="en", video=video("w"))
    store(root, "local", language="en")
    return root


def path(root):
    return root / ".knowquarry" / "library.sqlite3"


def sources(root):
    listed = services.library_tags(root).join(services.list_sources(root))
    return {source.title.removeprefix("Talk "): source for source in listed}


def tagged(root):
    return {n: source.tags for n, source in sources(root).items()}


def tag(root, names, *add, remove=()):
    listed = sources(root)
    services.change_tags(root, [listed[n] for n in names], add, remove)


def raw(root):
    with closing(sqlite3.connect(path(root))) as db:
        return {row[0] for row in db.execute("SELECT item FROM tagged")}


def test_no_file_means_no_tags_and_reading_creates_nothing(root):
    before = files(root)
    assert set(tagged(root).values()) == {()}
    assert files(root) == before and not path(root).exists()


def test_tags_are_shared_by_a_videos_languages_and_change_no_other_file(root):
    before = files(root)
    tag(root, ["v-en", "local"], "RAG", "评估")
    tag(root, ["w"], "rag")  # The same tag, spelled as it was first saved.
    assert tagged(root) == {
        "v-en": ("RAG", "评估"),
        "v-fr": ("RAG", "评估"),
        "w": ("RAG",),
        "local": ("RAG", "评估"),
    }
    after = files(root)
    assert after.pop(path(root)) and after == before
    assert path(root).stat().st_mode & 0o777 == 0o600
    listed = list(sources(root).values())
    assert tag_counts(listed) == {"RAG": 4, "评估": 3}
    assert tag_options(listed)[1:] == [("RAG (4)", "RAG"), ("评估 (3)", "评估")]
    assert len(LibraryFilter(tag="评估").apply(listed)) == 3
    assert len(LibraryFilter(tag="评估", language="fr").apply(listed)) == 1
    assert LibraryFilter(tag="RAG").describe() == "Tag: RAG"
    assert LibraryFilter(tag="RAG").active
    assert LibraryFilter(tag="gone").keeps(listed).tag == ALL
    tag(root, ["v-fr"], remove=["rag"])
    assert tagged(root)["v-en"] == ("评估",) and tagged(root)["w"] == ("RAG",)


@pytest.mark.parametrize(
    "name", ["", "  ", "x" * 41, "a,b", "a，b", "a\x1b[31m", "a\u202eb", "a\u200bb"]
)
def test_unusable_names_are_refused_and_nothing_is_saved(root, name):
    with pytest.raises(Failure):
        tag(root, ["w"], "good", name)
    assert not path(root).exists()


def test_names_are_tidied_and_width_and_case_do_not_make_another_tag(root):
    tag(root, ["w"], "  Coding \n agents ", "ＡＩ", "ai", "Straße", "STRASSE")
    assert tagged(root)["w"] == ("ＡＩ", "Coding agents", "Straße")


def test_rename_and_merge(root):
    tag(root, ["v-en", "w"], "ml")
    tag(root, ["w", "local"], "Machine learning")
    assert services.rename_tag(root, "ml", "ML") == "ML"  # Only the spelling.
    before = path(root).read_bytes()
    with pytest.raises(tags.TagExists) as found:
        services.rename_tag(root, "ML", "machine LEARNING")
    assert found.value.name == "Machine learning"
    assert path(root).read_bytes() == before
    name = services.rename_tag(root, "ML", "machine LEARNING", merge=True)
    assert name == "Machine learning"
    assert set(tagged(root).values()) == {("Machine learning",)}
    assert services.rename_tag(root, name, "学习") == "学习"
    assert set(tagged(root).values()) == {("学习",)}
    with pytest.raises(Failure, match="no longer exists"):
        services.rename_tag(root, "ML", "x")


def test_deleting_drops_tags_only_with_the_last_language(root):
    tag(root, ["v-en", "w", "local"], "keep")
    listed = sources(root)
    services.remove_sources(root, [listed["v-en"].source_id])
    assert tagged(root)["v-fr"] == ("keep",)
    services.remove_sources(root, [listed["v-fr"].source_id])
    assert raw(root) == {tags.item_of(listed["w"]), tags.item_of(listed["local"])}
    services.remove_sources(root, [listed["w"].source_id, listed["local"].source_id])
    assert raw(root) == set()
    # Fetched again, the video starts without tags.
    store(root, "v-en", language="en", video=video("v"))
    assert tagged(root) == {"v-en": ()}


def damage(root, source):
    meta = root / "sources" / "local" / source.source_id[6:] / "metadata.json"
    meta.chmod(0o600)
    meta.write_text("{}")


def test_an_unreadable_transcript_keeps_a_videos_tags(root):
    tag(root, ["v-en", "w", "local"], "keep")
    listed = sources(root)
    damage(root, listed["v-fr"])  # It can't say that it belongs to video v.
    services.remove_sources(root, [listed["v-en"].source_id, listed["local"].source_id])
    # The local import's own tags are certainly over.
    assert raw(root) == {tags.item_of(listed["v-en"]), tags.item_of(listed["w"])}
    assert tagged(root) == {"w": ("keep",)}


def test_tags_left_by_an_older_version_never_count_and_go_at_the_next_change(root):
    tag(root, ["v-en"], "old")
    tag(root, ["w"], "other")
    listed = sources(root)
    # Version 0.4.0 deletes transcripts without knowing about tags.
    services.library_data.move_to_trash(
        root, source_ids=[listed["v-en"].source_id, listed["v-fr"].source_id]
    )
    now = list(sources(root).values())
    assert tag_counts(now) == {"other": 1}
    services.change_tags(root, [listed["w"]], ["new"], listed=now)
    assert raw(root) == {tags.item_of(listed["w"])}
    store(root, "v-en", language="en", video=video("v"))
    assert tagged(root)["v-en"] == ()


def test_a_missing_sources_folder_is_not_taken_for_an_empty_library(root):
    tag(root, ["w"], "keep")
    source = sources(root)["w"]
    (root / "sources").rename(root / "elsewhere")
    services.change_tags(root, [source], ["more"])
    (root / "elsewhere").rename(root / "sources")
    assert tagged(root)["w"] == ("keep", "more")


def test_the_library_is_not_read_again_when_every_tagged_item_is_known(
    root, monkeypatch
):
    tag(root, ["w"], "one")
    listed = list(sources(root).values())
    monkeypatch.setattr(services, "list_sources", never)
    services.change_tags(root, listed, ["two"], listed=listed)
    services.rename_tag(root, "two", "three", listed=listed)


def newer(root):
    tag(root, ["w"], "x")
    with closing(sqlite3.connect(path(root))) as db:
        db.execute("PRAGMA user_version = 2")


def foreign(root):
    path(root).parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path(root))) as db:
        db.execute("CREATE TABLE other (x)")


def garbage(root):
    path(root).parent.mkdir(exist_ok=True)
    path(root).write_bytes(b"not a database, but long enough to be read as one" * 40)


def truncated(root):
    tag(root, ["w"], "x")
    path(root).write_bytes(path(root).read_bytes()[:5000])


def no_tables(root):
    path(root).parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path(root))) as db:
        db.execute("PRAGMA user_version = 1")


BROKEN = [
    (newer, "newer KnowQuarry"),
    (foreign, "isn't a KnowQuarry tag file"),
    (garbage, "damaged"),
    (truncated, "damaged"),
    (no_tables, "damaged"),
]


@pytest.mark.parametrize(("spoil", "message"), BROKEN)
def test_an_unusable_file_is_reported_and_never_overwritten(root, spoil, message):
    listed = services.list_sources(root)
    spoil(root)
    before = path(root).read_bytes()
    with pytest.raises(Failure, match=message):
        services.library_tags(root)
    with pytest.raises(Failure, match=message):
        services.change_tags(root, listed[:1], ["y"])
    with pytest.raises(Failure, match=message):
        services.rename_tag(root, "x", "y")
    # Deleting still works, and leaves the file alone.
    services.remove_sources(root, [listed[0].source_id])
    assert path(root).read_bytes() == before
    assert len(services.list_sources(root)) == 3


def test_an_empty_file_from_an_interrupted_start_is_used(root):
    path(root).parent.mkdir()
    path(root).touch()
    assert set(tagged(root).values()) == {()}
    tag(root, ["w"], "x")
    assert tagged(root)["w"] == ("x",)


def test_a_symlinked_file_is_refused(root, tmp_path):
    path(root).parent.mkdir()
    path(root).symlink_to(tmp_path / "outside")
    with pytest.raises(Failure, match="Unsafe"):
        tag(root, ["w"], "x")
    assert not (tmp_path / "outside").exists()


def test_a_read_only_file_can_be_read_but_not_changed(root):
    tag(root, ["w"], "x")
    path(root).chmod(0o400)
    assert tagged(root)["w"] == ("x",)
    with pytest.raises(Failure, match="Check access"):
        tag(root, ["w"], "y")
    assert tagged(root)["w"] == ("x",)


def test_a_failed_change_saves_nothing(root, monkeypatch):
    tag(root, ["w"], "x")
    before = path(root).read_bytes()

    def broken(_db, _known, _living):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(tags, "_prune", broken)
        with pytest.raises(KeyboardInterrupt):
            tag(root, ["w", "local"], "y", remove=["x"])
    assert path(root).read_bytes() == before
    tag(root, ["w"], "y")  # The file isn't left locked.
    assert tagged(root)["w"] == ("x", "y")


def test_another_window_saving_is_waited_for_then_explained(root, monkeypatch):
    tag(root, ["w"], "x")
    monkeypatch.setattr(tags, "WAIT_SECONDS", 0.05)
    with closing(sqlite3.connect(path(root), isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        assert tagged(root)["w"] == ("x",)
        with pytest.raises(Failure, match="another window"):
            tag(root, ["w"], "y")
    tag(root, ["w"], "y")


def test_two_processes_lose_no_tags(root):
    code = """
import sys
from pathlib import Path
from knowquarry import services
root, name = Path(sys.argv[1]), sys.argv[2]
listed = services.list_sources(root)
for n in range(25):
    services.change_tags(root, listed, [f"{name}{n}"], listed=listed)
"""
    running = [
        subprocess.Popen([sys.executable, "-c", code, str(root), name])
        for name in ("a", "b")
    ]
    assert [process.wait(60) for process in running] == [0, 0]
    assert {len(names) for names in tagged(root).values()} == {50}


def test_tagging_needs_none_of_the_workspace_locks(root):
    with (
        runtime.exclusive_run(root, "x", ".batch.lock"),
        runtime.exclusive_run(root, "x"),
        runtime.exclusive_run(root, "x", ".acquisition.lock"),
        services.library_data.weekly.workspace_state(root),
    ):
        tag(root, ["w"], "x")
        services.rename_tag(root, "x", "y")
    assert tagged(root)["w"] == ("y",)


def test_search_finds_the_same_before_and_after_tagging(mixed):
    root, _, _ids = mixed

    def results():
        index = search.Index(root)
        return repr(index.search(search.Scope.TRANSCRIPTS, "Synthetic"))

    before = results()
    services.change_tags(root, services.list_sources(root), ["Synthetic"])
    assert results() == before


async def library(app, pilot):
    app.screen.action_library()
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, LibraryScreen)
    screen.query_one("#sources", DataTable).focus()
    await pilot.pause()
    return screen


def status(screen):
    return str(screen.query_one("#library-status", Static).render())


def fits(app):
    """Every button of the dialog is on the screen."""
    for button in app.screen.query(Button):
        assert button.region.height and app.screen.region.contains_region(button.region)


def run(location, steps, size=(120, 50)):
    asyncio.run(
        drive(KnowQuarryApp(config_path=location, probes=probes()[0]), steps, size)
    )


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_tag_five_rows_filter_restart_and_rename_with_the_keyboard(mixed, size):
    root, location, _ids = mixed
    before = files(root)

    async def first(app, pilot):
        screen = await library(app, pilot)
        for _ in range(5):
            await pilot.press("space", "down")
        assert shown_line(app).startswith("5 marked for tags · 7 transcripts")
        assert rows(screen)[0] == "✓ Talk a" and rows(screen)[5] == "Talk f"
        await pilot.press("space", "space")  # Marks and unmarks the sixth.
        await pilot.press("t")
        assert isinstance(app.screen, EditTags)
        fits(app)
        await pilot.press(*"agents", "enter")
        await pilot.press(*"eval")
        app.screen.query_one("#tag-save", Button).press()  # Typed, but not entered.
        await pilot.pause()
        assert app.screen is screen
        assert status(screen) == "Tags saved for 5 transcripts."
        assert screen.marked == set() and rows(screen)[0] == "Talk a"
        await pilot.press("f")
        await choose(app, pilot, tag="agents")
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert rows(screen) == [f"Talk {n}" for n in "abcde"]
        assert shown_line(app).startswith("5 of 7 transcripts · Tag: agents")

    async def second(app, pilot):
        screen = await library(app, pilot)
        assert tag_counts(screen.sources) == {"agents": 5, "eval": 5}
        screen.filter = LibraryFilter(tag="agents")
        screen.manage_tags()
        await pilot.pause()
        assert isinstance(app.screen, ManageTags)
        fits(app)
        # The first tag is chosen, and Enter goes to its name.
        await pilot.press("enter", "end", *" 2", "enter")
        await pilot.pause()
        assert status(screen) == "The tag agents is now agents 2."
        assert screen.filter.tag == "agents 2" and len(rows(screen)) == 5
        # Another tag's name asks first, and keeping both changes nothing.
        screen.manage_tags()
        await pilot.pause()
        app.screen.query_one("#tag-input", Input).value = "EVAL"
        app.screen.query_one("#tag-save", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, Ask)
        await pilot.press("escape")
        assert tag_counts(screen.sources) == {"agents 2": 5, "eval": 5}
        screen.rename_tag("agents 2", "EVAL")
        await pilot.pause()
        app.screen.query_one("#ask-merge", Button).press()
        await pilot.pause()
        assert status(screen) == "The tag agents 2 is now eval."
        assert tag_counts(screen.sources) == {"eval": 5}
        assert screen.filter.tag == "eval" and len(rows(screen)) == 5

    run(location, first, size)
    run(location, second, size)
    after = files(root)
    assert after.pop(path(root)) and after == before


def test_partly_shared_tags_change_only_when_asked(mixed):
    root, location, _ids = mixed
    listed = services.list_sources(root)
    services.change_tags(root, listed[:1], ["one"])
    services.change_tags(root, listed[:2], ["both", "gone"])

    async def steps(app, pilot):
        screen = await library(app, pilot)
        await pilot.press("space", "down", "space", "t")
        dialog = app.screen
        options = dialog.query_one("#tag-list", OptionList)

        def shown():
            return [
                str(options.get_option_at_index(n).prompt)
                for n in range(options.option_count)
            ]

        assert shown() == ["[✓] both", "[✓] gone", "[~] one"]
        options.focus()
        await pilot.press("end", "space")
        assert shown()[2] == "[✓] one"
        await pilot.press("space")
        assert shown()[2] == "[ ] one"
        await pilot.press("space")
        assert shown()[2] == "[~] one"
        await pilot.press("home", "space", "space")
        assert shown()[0] == "[✓] both"  # "Some" is only for tags that began so.
        await pilot.press("down", "space")
        dialog.query_one("#tag-input", Input).value = "bad\u202ename"
        dialog.query_one("#tag-save", Button).press()
        await pilot.pause()
        assert app.screen is dialog
        assert "invisible" in str(dialog.query_one("#tag-problem", Static).render())
        dialog.query_one("#tag-input", Input).value = "ONE， new"
        await pilot.press("escape")  # Cancel saves nothing.
        assert len(screen.marked) == 2
        assert tag_counts(screen.sources) == {"both": 2, "gone": 2, "one": 1}
        await pilot.press("t")
        app.screen.query_one("#tag-list").focus()
        await pilot.press("home", "down", "space")
        app.screen.query_one("#tag-input").focus()
        await pilot.press("enter")  # Nothing typed: save.
        await pilot.pause()
        assert app.screen is screen
        assert tag_counts(screen.sources) == {"both": 2, "one": 1}

    run(location, steps)


def test_the_dialog_starts_from_what_another_window_saved_and_adds_only_changes(mixed):
    root, location, _ids = mixed

    async def steps(app, pilot):
        screen = await library(app, pilot)
        listed = services.list_sources(root)
        services.change_tags(root, listed[:1], ["elsewhere"])
        await pilot.press("t")
        assert app.screen.names == {"elsewhere": "elsewhere"}
        # Removed in the other window meanwhile: saving something else won't revive it.
        services.change_tags(root, listed[:1], remove=["elsewhere"])
        await pilot.press(*"mine", "enter", "enter")
        await pilot.pause()
        assert tag_counts(screen.sources) == {"mine": 1}
        await pilot.press("t", "enter")
        await pilot.pause()
        assert status(screen) == "No tags were changed."

    run(location, steps)


def test_only_rows_in_view_stay_marked_and_the_current_row_is_the_default(mixed):
    _root, location, _ids = mixed

    async def steps(app, pilot):
        screen = await library(app, pilot)
        await pilot.press("space", "down", "down", "space")
        screen.query_one("#library-language", Select).value = "fr"
        await pilot.pause()
        assert [s.title for s in screen.to_tag()] == ["Talk c"]
        screen.query_one("#library-language", Select).value = ALL
        await pilot.pause()
        assert [s.title for s in screen.to_tag()] == ["Talk c"]
        screen.marked.clear()
        screen.query_one("#sources", DataTable).move_cursor(row=3)
        await pilot.pause()
        assert [s.title for s in screen.to_tag()] == ["Talk d"]

    run(location, steps)


@pytest.mark.parametrize(("spoil", "message"), [BROKEN[0], BROKEN[2]])
def test_the_library_works_without_its_tag_file(mixed, spoil, message):
    root, location, _ids = mixed
    if spoil is newer:
        services.change_tags(root, services.list_sources(root)[:1], ["x"])
        with closing(sqlite3.connect(path(root))) as db:
            db.execute("PRAGMA user_version = 2")
    else:
        spoil(root)
    before = path(root).read_bytes()

    async def steps(app, pilot):
        screen = await library(app, pilot)
        assert len(rows(screen)) == 7
        assert message in status(screen)
        assert "tags unavailable" in shown_line(app)
        await pilot.press("t")
        assert app.screen is screen and message in status(screen)
        await pilot.press("f")
        assert isinstance(app.screen, FilterLibrary)
        assert not app.screen.query("#filter-tag")
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert len(rows(screen)) == 7

    run(location, steps)
    assert path(root).read_bytes() == before


def test_markup_in_a_tag_is_shown_as_typed(mixed):
    root, location, _ids = mixed
    services.change_tags(root, services.list_sources(root), ["[red]x[/]"])

    async def steps(app, pilot):
        screen = await library(app, pilot)
        table = screen.query_one("#sources", DataTable)
        assert str(table.get_row_at(0)[2]) == "[red]x[/]"
        await pilot.press("f")
        control = app.screen.query_one("#filter-tag", Select)
        control.value = "[red]x[/]"
        await pilot.pause()
        assert "[red]x[/] (7)" in str(control.query_one("#label", Static).render())

    run(location, steps)


def older_version_deletes(root, *names):
    """As version 0.4.0 does it: the transcripts go, and the tag file isn't touched."""
    listed = sources(root)
    services.library_data.move_to_trash(
        root, source_ids=[listed[n].source_id for n in names]
    )


@pytest.mark.parametrize("listed", [True, False])
def test_a_tag_left_by_an_older_version_does_not_block_a_rename(root, listed):
    tag(root, ["v-en"], "ML")
    tag(root, ["w"], "agents")
    older_version_deletes(root, "v-en", "v-fr")
    known = {"listed": list(sources(root).values())} if listed else {}
    with pytest.raises(Failure, match="no longer exists"):
        services.rename_tag(root, "ML", "other", **known)
    assert services.rename_tag(root, "agents", "ml", **known) == "ml"
    assert tagged(root)["w"] == ("ml",) and len(raw(root)) == 1


def test_a_tag_left_by_an_older_version_does_not_lend_its_spelling(root):
    tag(root, ["v-en"], "ML")
    older_version_deletes(root, "v-en", "v-fr")
    tag(root, ["w"], "ml")
    assert tagged(root)["w"] == ("ml",) and len(raw(root)) == 1


def test_hidden_tags_that_must_be_kept_do_not_get_in_the_way_either(root):
    tag(root, ["v-en"], "ML", "Eval")
    tag(root, ["w"], "agents")
    older_version_deletes(root, "v-en")
    damage(root, sources(root)["v-fr"])  # So video v's tags can't be cleaned up.
    with pytest.raises(Failure, match="no longer exists"):
        services.rename_tag(root, "ML", "other")
    assert services.rename_tag(root, "agents", "ml") == "ml"
    tag(root, ["local"], "eval")
    assert tagged(root) == {"w": ("ml",), "local": ("eval",)}
    # The video's own tags are still there when it can be read again.
    store(root, "v-again", language="de", video=video("v"))
    assert tagged(root)["v-again"] == ("eval", "ml")


def test_another_windows_new_import_still_asks_before_merging(root):
    tag(root, ["w"], "agents")
    before = list(sources(root).values())
    store(root, "new", language="en", video=video("n"))
    tag(root, ["new"], "ML")
    with pytest.raises(tags.TagExists):  # Not in the stale list, but really in use.
        services.rename_tag(root, "agents", "ml", listed=before)
    assert tagged(root)["new"] == ("ML",) and tagged(root)["w"] == ("agents",)


@pytest.fixture
def locked(root):
    """A tagged workspace whose .knowquarry folder can't be entered."""
    tag(root, ["w"], "x")
    folder = path(root).parent
    folder.chmod(0o000)
    if os.access(folder, os.X_OK):
        pytest.skip("This user can enter any folder.")
    yield root
    folder.chmod(0o700)


def test_a_folder_without_access_is_explained_and_deleting_still_works(locked):
    listed = services.list_sources(locked)
    attempts = (
        lambda: services.library_tags(locked),
        lambda: services.change_tags(locked, listed, ["y"]),
        lambda: services.rename_tag(locked, "x", "y"),
    )
    for attempt in attempts:
        with pytest.raises(Failure, match="Check access") as found:
            attempt()
        assert str(locked) not in str(found.value)  # No raw path or system error.
    trash = services.remove_sources(locked, [listed[0].source_id])
    assert trash.is_dir() and len(services.list_sources(locked)) == 3


def loop(root):
    path(root).parent.mkdir()
    path(root).symlink_to(path(root))


def looped_folder(root):
    path(root).parent.symlink_to(path(root).parent)


def folder_in_its_place(root):
    path(root).mkdir(parents=True)


def linked_folder(root):
    elsewhere = root.parent / "elsewhere"
    elsewhere.mkdir()
    path(root).parent.symlink_to(elsewhere)


@pytest.mark.parametrize("spoil", [loop, folder_in_its_place, linked_folder])
def test_an_unsafe_place_for_the_file_never_stops_a_deletion(root, spoil):
    spoil(root)
    listed = services.list_sources(root)
    with pytest.raises(Failure):
        services.library_tags(root)
    with pytest.raises(Failure):
        services.change_tags(root, listed, ["x"])
    services.remove_sources(root, [listed[0].source_id])
    assert len(services.list_sources(root)) == 3
    assert not list(root.parent.glob("elsewhere/*"))


@pytest.mark.parametrize("spoil", [loop, looped_folder])
def test_a_loop_of_links_is_explained_and_is_not_an_empty_collection(root, spoil):
    spoil(root)
    with pytest.raises(Failure, match="Check access") as found:
        services.library_tags(root)
    assert str(root) not in str(found.value)


def test_only_a_missing_file_means_no_tags(root):
    assert services.library_tags(root).items == {}  # Not even a folder yet.
    path(root).parent.mkdir()
    assert services.library_tags(root).items == {}
    path(root).parent.rmdir()
    path(root).parent.write_text("")  # A file where the folder belongs.
    assert services.library_tags(root).items == {}


def test_deleting_without_access_to_tags_updates_the_list(mixed):
    root, location, ids = mixed
    services.change_tags(root, services.list_sources(root), ["x"])
    folder = path(root).parent

    async def steps(app, pilot):
        screen = await library(app, pilot)
        folder.chmod(0o000)
        if os.access(folder, os.X_OK):
            return
        screen.apply_removal(True, (ids["g"],))
        await pilot.pause()
        assert "Talk g" not in rows(screen) and len(rows(screen)) == 6
        assert status(screen).startswith("Moved to Library Trash")
        assert "tags unavailable" in shown_line(app)

    try:
        run(location, steps)
    finally:
        folder.chmod(0o700)


@pytest.mark.parametrize("name", ["", "   ", "a\x1b[31m", "a,b", " padded", b"\xff"])
def test_a_name_that_cannot_have_been_saved_means_damage(root, name):
    tag(root, ["w"], "good")
    with closing(sqlite3.connect(path(root))) as db, db:
        db.execute("INSERT INTO tags(key, name) VALUES ('odd', ?)", (name,))
        db.execute("INSERT INTO tagged SELECT 'x', id FROM tags WHERE key = 'odd'")
    with pytest.raises(Failure, match="damaged"):
        services.library_tags(root)


def test_renaming_without_a_file_does_not_create_one(root):
    with pytest.raises(Failure, match="no longer exists"):
        services.rename_tag(root, "x", "y")
    assert not path(root).exists()


def test_tagging_leaves_the_shared_database_at_its_version(root):
    with services.library_data.weekly.workspace_state(root) as db:
        before = db.execute("PRAGMA user_version").fetchone()
    state = (root / "weekly.sqlite3").read_bytes()
    tag(root, ["w"], "x")
    assert (root / "weekly.sqlite3").read_bytes() == state
    with services.library_data.weekly.workspace_state(root) as db:
        assert db.execute("PRAGMA user_version").fetchone() == before


def test_a_new_analysis_keeps_the_tags(bench):
    (sid,) = bench.add("a")
    services.change_tags(bench.root, services.list_sources(bench.root), ["keep"])
    before = path(bench.root).read_bytes()
    notes = {
        services.analyze_source(bench.root, chosen.request(sid)).path
        for chosen in (bench.settings, replace(bench.settings, model="codex-other"))
    }
    assert bench.calls == ["a", "a"]
    assert len(notes) == 2  # Two analyses of the same transcript.
    assert path(bench.root).read_bytes() == before
    now = services.library_tags(bench.root).join(services.list_sources(bench.root))
    assert tag_counts(now) == {"keep": 1}


def test_space_marks_rows_only_in_the_list(mixed):
    _root, location, _ids = mixed

    async def steps(app, pilot):
        screen = await library(app, pilot)
        screen.query_one("#library-filter", Button).focus()
        await pilot.press("space")
        assert app.screen is screen and screen.marked == set()
        screen.query_one("#sources").focus()
        await pilot.press("space")
        assert len(screen.marked) == 1

    run(location, steps)


def test_a_typed_start_completes_a_tag_with_the_right_arrow(mixed):
    root, location, _ids = mixed
    services.change_tags(root, services.list_sources(root)[:1], ["[red]Agents[/]"])

    async def steps(app, pilot):
        screen = await library(app, pilot)
        await pilot.press("down", "t", *"[RED]a")
        await pilot.pause(0.2)
        await pilot.press("right")
        assert app.screen.query_one("#tag-input", Input).value == "[red]Agents[/]"
        await pilot.press("enter", "enter")
        await pilot.pause()
        assert tag_counts(screen.sources) == {"[red]Agents[/]": 2}

    run(location, steps)


ODD = ["[/x]", "[@click=app.quit]Quit[/]", "[red", "评估【一】", "العربية"]


@pytest.mark.parametrize("size", [(90, 34), (60, 20)])
def test_every_dialog_shows_tags_as_typed(mixed, size):
    root, location, _ids = mixed
    services.change_tags(root, services.list_sources(root), ODD)

    def prompts(app):
        options = app.screen.query_one("#tag-list", OptionList)
        return [
            str(options.get_option_at_index(n).prompt)
            for n in range(options.option_count)
        ]

    async def steps(app, pilot):
        screen = await library(app, pilot)
        await pilot.press("t")
        assert sorted(prompts(app)) == sorted(f"[✓] {name}" for name in ODD)
        await pilot.press("escape")
        screen.manage_tags()
        await pilot.pause()
        assert sorted(prompts(app)) == sorted(f"{n} · 7 transcripts" for n in ODD)
        await pilot.press("escape")
        screen.rename_tag(ODD[0], ODD[1])
        await pilot.pause()
        said = str(app.screen.query_one("#ask-text", Static).render())
        assert ODD[0] in said and ODD[1] in said
        await pilot.press("escape", "f")
        control = app.screen.query_one("#filter-tag", Select)
        control.expanded = True
        await pilot.pause()
        control.expanded = False
        for name in ODD:
            control.value = name
            await pilot.pause()
            label = control.query_one("#label", Static).render()
            assert str(label) == f"{name} (7)" and not label.spans
        app.screen.query_one("#filter-apply", Button).press()
        await pilot.pause()
        assert f"Tag: {ODD[-1]}" in shown_line(app)

    run(location, steps, size)


def test_an_unusable_file_is_reported_even_in_an_empty_library(tmp_path):
    root = (tmp_path / "ws").resolve()
    root.mkdir()
    garbage(root)
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=root, runtime="codex", model="m"), location)

    async def steps(app, pilot):
        screen = await library(app, pilot)
        assert "No transcripts yet" in status(screen) and "damaged" in status(screen)
        assert shown_line(app) == "0 transcripts · tags unavailable"

    run(location, steps)


def test_saving_that_leaves_nothing_to_show_says_so(mixed):
    root, location, _ids = mixed
    listed = services.list_sources(root)
    services.change_tags(root, listed, ["x"])

    async def steps(app, pilot):
        screen = await library(app, pilot)
        screen.filtered(LibraryFilter(tag="x", language="fr"))
        assert rows(screen) == ["Talk c"]
        screen.save_tags(screen.visible_sources, TagChoice((), ("x",)))
        assert rows(screen) == []
        assert status(screen) == f"Tags saved for 1 transcript. {NO_MATCH}"
        screen.filtered(LibraryFilter())
        assert status(screen) == ""

    run(location, steps)
