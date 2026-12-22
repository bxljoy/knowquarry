"""The offline preview and weekly queue are gone, and what they left behind is safe."""

import asyncio
import importlib.util
import json
import subprocess

import legacy
import pytest
from fake_claude import FakeClaude
from test_batch import bench  # noqa: F401
from test_engines import opened, pressed
from test_ui import drive, next_step, probes, text
from test_youtube import KNOWQUARRY
from textual.widgets import Button, DataTable, OptionList, RadioButton

from knowquarry import batch, collection, config, engines, note_access, search, services
from knowquarry.batch_ui import Ask, BatchScreen, ChooseBatch
from knowquarry.library_ui import LibraryScreen
from knowquarry.notes_ui import NoteReader
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import DashboardScreen, KnowQuarryApp, SetupScreen

GONE = ("offline", "preview", "queue", "mock", "weekly")


def app_for(tmp_path, root, body=""):
    """The app with a hand-written configuration, as an older version saved it."""
    location = tmp_path / "config.toml"
    location.write_text(f'version = 1\nworkspace = "{root}"\n{body}')
    fake, _ = probes()  # Codex is ready, which must not matter.
    return KnowQuarryApp(config_path=location, probes=fake), location


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


async def click(app, pilot, selector):
    app.screen.query_one(selector, Button).press()
    await pilot.pause()


@pytest.fixture
def old(bench):  # noqa: F811
    """A workspace as version 0.3.0 could leave it."""
    ids = bench.add("a", "b", "c")
    bench.real = services.analyze_source(bench.root, bench.settings.request(ids[0]))
    # Newer than the real note of the same transcript.
    bench.old = [legacy.preview(bench.root, sid) for sid in ids[:2]]
    legacy.queue(bench.root, ids[:1], state="completed", note=bench.old[0])
    legacy.queue(bench.root, ids[1:2], state="running")
    legacy.queue(bench.root, ids[2:])
    digests = bench.root / "digests"
    digests.mkdir()
    (digests / "2026-W51.md").write_text("# Weekly reading index 2026-W51\n")
    bench.ids = ids
    return bench


MOCK = '[analysis]\nruntime = "mock"\nprofile = "general"\noutput_language = "source"\ntimeout_seconds = 600\n'


@pytest.mark.parametrize("body", [MOCK, ""])
def test_an_old_workspace_opens_unchanged(old, tmp_path, body):
    app, location = app_for(tmp_path, old.root, body)
    before, saved = files(old.root), location.read_bytes()

    async def steps(app, pilot):
        assert isinstance(app.screen, DashboardScreen)
        assert "AI engine        Not set up" in text(app, "#settings")
        assert "AI analysis: Not set up" in text(app, "#health")
        makers = [str(app.screen.query_one(DataTable).get_row_at(i)[2]) for i in (0, 1)]
        assert makers == ["Old preview (no AI)"] * 2
        app.screen.action_library()
        await pilot.pause()
        table = app.screen.query_one("#sources", DataTable)
        notes = [str(table.get_row_at(i)[-1]) for i in range(3)]
        assert notes == ["Partial note", "Old preview", "—"]  # The real note first.
        await click(app, pilot, "#library-open")
        await app.workers.wait_for_complete()
        assert isinstance(app.screen, NoteReader)
        await pilot.press("escape")

    asyncio.run(drive(app, steps))
    assert files(old.root) == before and location.read_bytes() == saved
    assert old.calls == ["a"]


def test_old_previews_never_count_as_ai_notes(old):
    analyzed = {c.source.source_id: c.analyzed for c in batch.candidates(old.root)}
    assert analyzed == dict(zip(old.ids, (True, False, False)))
    reviewed = batch.review(old.root, old.ids, old.settings)
    assert [item.outcome for item in reviewed.items] == ["cached", "send", "send"]
    index = search.Index(old.root)
    assert len(index.search("notes", "about").hits) == 1
    index.close()
    read = note_access.reading(old.root, old.old[1]).markdown
    assert "Extracts only. This preview does not explain the material." in read
    assert "Extracts only" not in note_access.reading(old.root, old.real.path).markdown
    assert '"runtime": "mock"' in note_access.evidence(old.root, old.old[1])


def test_collection_and_deletion_keep_old_queue_records(old):
    collection.subscribe(old.root, "@example", collection.Preferences())
    assert [job["source_id"] for job in legacy.jobs(old.root)] == sorted(old.ids)
    services.remove_sources(old.root, old.ids[:1])
    assert [job["source_id"] for job in legacy.jobs(old.root)] == sorted(old.ids[1:])
    assert not (old.root / "analyses" / old.ids[0][6:] / "missing").exists()
    assert old.old[1].is_file() and (old.root / "digests" / "2026-W51.md").is_file()


def test_without_an_engine_everything_local_works_and_analysis_explains(
    bench,  # noqa: F811
    tmp_path,
):
    bench.add("a", "b")
    app, location = app_for(tmp_path, bench.root, MOCK)
    saved = location.read_bytes()

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        await click(app, pilot, "#library-read")
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")

        await click(app, pilot, "#library-analyze")
        assert isinstance(app.screen, Ask)
        assert "Nothing was sent" in text(app, "#ask-text")
        await click(app, pilot, "#ask-keep")
        assert app.screen is library

        library.more_actions()
        await pilot.pause()
        await click(app, pilot, "#library-batch")
        assert isinstance(app.screen, Ask)
        await click(app, pilot, "#ask-settings")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, SetupScreen)
        # Codex is ready, but choosing it is up to the user.
        assert pressed(app) == engines.NONE
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        assert "no transcript can be sent" in text(app, "#disclosure")
        assert location.read_bytes() == saved
        while app.screen.query_one("#steps").current != "environment":
            app.screen.action_back()
            await pilot.pause()
        app.screen.action_back()
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)
        assert len(app.screen_stack) == 2

    asyncio.run(drive(app, steps))
    assert bench.calls == [] and not (bench.root / ".knowquarry").exists()
    assert location.read_bytes() == saved


def test_choosing_an_engine_afterwards_is_used_by_the_library(bench, tmp_path):  # noqa: F811
    bench.add("a")
    app, location = app_for(tmp_path, bench.root, MOCK)

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        app.screen.offer_setup()
        await pilot.pause()
        await click(app, pilot, "#ask-settings")
        await app.workers.wait_for_complete()
        await pilot.pause()
        app.screen.query_one("#engine-codex", RadioButton).value = True
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        await pilot.click("#save")
        await pilot.pause()
        await pilot.click("#replace")
        await pilot.pause()
        await app.workers.wait_for_complete()
        app.screen.action_library()
        await pilot.pause()
        await click(app, pilot, "#library-analyze")
        assert app.screen.query("#consent-send")

    asyncio.run(drive(app, steps))
    assert config.load(location).runtime == "codex" and bench.calls == []


def test_a_paused_batch_stays_reachable_without_an_engine(bench, tmp_path):  # noqa: F811
    ids = bench.add("a", "b")
    bench.plan(a="quota")
    bench.run(bench.review(ids))
    app, _ = app_for(tmp_path, bench.root, MOCK)

    async def steps(app, pilot):
        app.screen.action_library()
        await pilot.pause()
        app.screen.open_batch()
        await pilot.pause()
        assert isinstance(app.screen, BatchScreen)
        await click(app, pilot, "#batch-continue")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert len(app.screen.reviewed.send) == 1

    asyncio.run(drive(app, steps))


def test_nothing_in_the_app_leads_to_the_removed_workflows(old, tmp_path):
    claude = FakeClaude(tmp_path / "claude-bin")
    app, _ = app_for(tmp_path, old.root, '[analysis]\nruntime = "codex"\n')

    def labels(app):
        screen = app.screen
        found = [str(b.label) for b in screen.query(Button)]
        found += [str(b.label) for b in screen.query(RadioButton)]
        found += [str(b.id) for b in screen.query("*") if b.id]
        found += [b.binding.description for b in screen.active_bindings.values()]
        found += [c.title + c.help for c in app.get_system_commands(screen)]
        return " ".join(found).casefold()

    async def steps(app, pilot):
        seen = [labels(app)]
        app.screen.action_library()
        await pilot.pause()
        library = app.screen
        assert isinstance(library, LibraryScreen)
        for row in range(3):
            library.query_one("#sources", DataTable).move_cursor(row=row)
            await pilot.pause()
            seen.append(labels(app))
            library.more_actions()
            await pilot.pause()
            seen.append(labels(app))
            await pilot.press("escape")
        library.open_batch()
        await pilot.pause()
        assert isinstance(app.screen, ChooseBatch)
        assert app.screen.query_one("#choose-list", OptionList).option_count == 2
        seen.append(labels(app))
        await pilot.press("escape")
        await opened(app, pilot, SetupScreen(app.saved_config()))
        seen.append(labels(app))
        for word in GONE:
            assert not [x for x in seen if word in x], word

    asyncio.run(drive(app, steps))
    assert claude.calls == [] and old.calls == ["a"]


def run(root, *args):
    return subprocess.run(
        [KNOWQUARRY, "--workspace", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "args",
    [("discover", "x.json"), ("status",), ("retry",), ("run",), ("digest",)],
)
def test_queue_commands_are_gone_and_change_nothing(old, args):
    before = files(old.root)
    result = run(old.root, *args)
    assert result.returncode == 2 and "invalid choice" in result.stderr
    assert files(old.root) == before


def test_the_analyze_command_never_picks_an_engine(old):
    before = files(old.root)
    sid = old.ids[2]
    for args, words in (
        ((), "Choose who analyzes"),
        (("--provider", "mock"), "offline preview was removed"),
        (("--provider", "codex"), "disabled"),
    ):
        result = run(old.root, "analyze", sid, *args)
        assert result.returncode == 2 and words in result.stderr, args
    assert files(old.root) == before and old.calls == ["a"]
    listed = json.loads(run(old.root, "doctor").stdout)
    assert set(listed["analysis_engines"]) == {"codex", "claude-plan", "antigravity"}
    usage = run(old.root, "--help").stdout.casefold()
    assert not any(word in usage for word in GONE)


def test_the_package_has_no_preview_worker():
    for name in ("mock", "queue_ui"):
        assert importlib.util.find_spec(f"knowquarry.{name}") is None


def test_no_engine_is_saved_in_a_way_older_versions_can_read(tmp_path):
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=tmp_path), location)
    assert "runtime" not in location.read_text()  # They read that as no remote engine.
    assert config.load(location).runtime is None
