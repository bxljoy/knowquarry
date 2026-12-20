"""Headless tests of the setup wizard and dashboard. No terminal, network or model."""

import asyncio
import json
import os
import stat
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    DirectoryTree,
    Input,
    RadioButton,
    Select,
    Static,
    TextArea,
)

from knowquarry import (
    archive,
    claude_code,
    codex,
    collection,
    config,
    engines,
    install,
    services,
    weekly,
    youtube,
)
from knowquarry.archive import Failure
from knowquarry.library_ui import (
    AcquireScreen,
    ConfirmAnalysis,
    ImportScreen,
    LibraryScreen,
)
from knowquarry.notes_ui import (
    EvidenceScreen,
    NoteReader,
    OpenNoteScreen,
)
from knowquarry.queue_ui import QueueScreen
from knowquarry.runtime import ErrorCode
from knowquarry.services import Check
from knowquarry.subscriptions_ui import (
    CollectionScreen,
    SubscriptionForm,
    SubscriptionsScreen,
)
from knowquarry.tools_ui import YouTubeSetupScreen
from knowquarry.transcript_ui import TranscriptReader
from knowquarry.ui import (
    ConfirmReplace,
    DashboardScreen,
    KnowQuarryApp,
    Probes,
    SetupScreen,
)

READY = youtube.Tooling(
    executable="/fake/yt-dlp",
    version="2026.12.12",
    age_days=5,
    accepts_options=True,
    ejs="0.9.0",
    runtimes=(youtube.Runtime("node", "/fake/node", "26.15.0", True),),
    detected_runtimes=("node",),
)


def never(*_args, **_kwargs):
    raise AssertionError("nothing may be installed in this test")


def probes(
    login="chatgpt",
    installed=True,
    models=("gpt-6.2-sol", "other-model"),
    tools=READY,
    claude=None,
):
    calls = []

    def checks():
        found = {"installed": installed, "version": "codex-cli 0.0.0", "login": login}
        found["claude"] = claude or {}
        signed_in = login == "chatgpt"
        return [
            Check("Python", "ok", "3.12"),
            Check(
                "Codex sign-in",
                "ok" if signed_in else "warning",
                "Signed in with ChatGPT" if signed_in else "Not signed in",
            ),
        ], found

    def sign_in(_app):
        calls.append("sign_in")

    return Probes(
        checks=checks,
        models=lambda: list(models) or None,
        efforts=lambda _provider, _model: (),
        readiness=lambda _provider: engines.Readiness(True, "Ready."),
        sign_in=sign_in,
        youtube=lambda: tools,
        install_plan=lambda _tooling: None,
        install_run=never,
        install_verify=never,
    ), calls


async def drive(app, steps, size=(120, 50)):
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        await steps(app, pilot)


def text(app, selector):
    return str(app.screen.query_one(selector, Static).render())


async def next_step(app, pilot):
    await pilot.click("#next")
    # Textual ignores repeat presses during a button's 0.2 s press animation.
    await pilot.pause(0.25)


def test_first_run_wizard_writes_config_and_opens_dashboard(tmp_path):
    location = tmp_path / "cfg" / "config.toml"
    workspace = tmp_path / "ws"
    fake, _ = probes()

    async def steps(app, pilot):
        assert isinstance(app.screen, SetupScreen)
        assert "Python" in text(app, "#checks")
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(workspace)
        await pilot.pause()
        assert "doesn't exist yet" in text(app, "#workspace-state")
        await next_step(app, pilot)
        # Codex signed in with ChatGPT is preselected.
        assert app.screen.query_one("#engine-codex", RadioButton).value
        await next_step(app, pilot)
        assert app.screen.query_one("#model-choice", Select).value == ""
        assert "Step 4 of 8" in text(app, "#wizard-step")
        await next_step(app, pilot)
        await next_step(app, pilot)
        app.screen.query_one("#language-choice", Select).value = "zh-CN"
        await next_step(app, pilot)
        # YouTube is optional and off by default.
        assert app.screen.query_one("#steps").current == "youtube"
        assert not app.screen.query_one("#youtube-enabled", Select).value
        assert "Off." in text(app, "#youtube-status")
        await next_step(app, pilot)
        assert "OpenAI" in text(app, "#disclosure")
        assert "additional ChatGPT credits" in text(app, "#disclosure")
        assert (
            not workspace.exists() and not location.exists()
        )  # Nothing written before Save.
        await pilot.click("#save")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    saved = config.load(location)
    assert saved == config.Config(
        workspace=workspace,
        runtime="codex",
        output_language="zh-CN",
    )
    assert workspace.is_dir() and stat.S_IMODE(workspace.stat().st_mode) == 0o700


def test_without_codex_defaults_to_preview_and_skips_model(tmp_path):
    location = tmp_path / "config.toml"
    fake, _ = probes(installed=False, login="unavailable")

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        await next_step(app, pilot)
        assert app.screen.query_one("#engine-codex", RadioButton).disabled
        assert app.screen.query_one("#engine-mock", RadioButton).value
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "profile"
        await next_step(app, pilot)
        await next_step(app, pilot)
        await next_step(app, pilot)
        assert "stays on this computer" in text(app, "#disclosure")
        await pilot.click("#save")
        await pilot.pause()
        await app.workers.wait_for_complete()

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    assert config.load(location).runtime == "mock"


def test_signed_out_codex_offers_official_sign_in(tmp_path):
    fake, calls = probes(login="signed_out")

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        await next_step(app, pilot)
        assert app.screen.query_one("#engine-mock", RadioButton).value
        assert app.screen.query_one("#sign-in").display
        await pilot.click("#sign-in")
        await pilot.pause()
        await app.workers.wait_for_complete()

    asyncio.run(
        drive(KnowQuarryApp(config_path=tmp_path / "c.toml", probes=fake), steps)
    )
    assert calls == ["sign_in"]


def test_foreign_folder_needs_confirmation(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    (folder / "taxes.pdf").write_text("private")
    fake, _ = probes()

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(folder)
        await pilot.pause()
        await next_step(app, pilot)
        assert "Confirm" in text(app, "#error")
        assert app.screen.query_one("#steps").current == "workspace"
        app.screen.query_one("#workspace-confirm", Checkbox).value = True
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "engine"

    asyncio.run(
        drive(KnowQuarryApp(config_path=tmp_path / "c.toml", probes=fake), steps)
    )
    assert [p.name for p in folder.iterdir()] == ["taxes.pdf"]


def existing_workspace(root):
    key = "a" * 64
    source = root / "sources" / "local" / key
    source.mkdir(parents=True)
    (source / "metadata.json").write_text(json.dumps({"title": "A recorded talk"}))
    note = root / "analyses" / key / ("b" * 64)
    note.mkdir(parents=True)
    (note / "learning-notes.md").write_text("# Notes\n")
    (note / "validation.json").write_text(json.dumps({"coverage": "complete"}))
    (note / "manifest.json").write_text(json.dumps({"runtime": "codex"}))


def test_existing_config_opens_dashboard_with_notes(tmp_path):
    workspace = tmp_path / "ws"
    existing_workspace(workspace)
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace, runtime="codex"), location)
    fake, _ = probes(login="signed_out")

    async def steps(app, pilot):
        assert isinstance(app.screen, DashboardScreen)
        assert "1 source · 1 recent note" in text(app, "#counts")
        table = app.screen.query_one("#notes", DataTable)
        assert table.row_count == 1 and list(map(str, table.get_row_at(0)[:3])) == [
            "A recorded talk",
            "complete",
            "codex",
        ]
        assert "Codex isn't signed in" in text(app, "#health")

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))


def test_workspace_below_a_symlinked_folder_lists_notes(tmp_path):
    real = tmp_path / "real"
    existing_workspace(real / "ws")
    (tmp_path / "alias").symlink_to(real)
    summary = services.workspace_summary(tmp_path / "alias" / "ws")
    assert summary.state == "knowquarry" and summary.sources == 1
    assert [n.title for n in summary.notes] == ["A recorded talk"]
    # The workspace itself being a link stays unusable.
    (tmp_path / "linked-ws").symlink_to(real / "ws")
    assert services.workspace_summary(tmp_path / "linked-ws").state == "unusable"


def test_review_warns_when_codex_is_not_signed_in(tmp_path):
    fake, _ = probes(login="signed_out")

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        await next_step(app, pilot)
        app.screen.query_one("#engine-codex", RadioButton).value = True
        await pilot.pause()
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        assert "isn't signed in" in text(app, "#disclosure")
        assert "never fall back" in text(app, "#disclosure")

    asyncio.run(
        drive(KnowQuarryApp(config_path=tmp_path / "c.toml", probes=fake), steps)
    )


def test_replacing_config_requires_confirmation(tmp_path):
    workspace = tmp_path / "ws"
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    original = location.read_bytes()
    fake, _ = probes()

    async def go_to_review(app, pilot):
        app.screen.query_one("#profile-ai-engineering", RadioButton).value = True
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        await pilot.click("#save")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmReplace)

    async def keep(app, pilot):
        await go_to_review(app, pilot)
        await pilot.click("#keep")
        await pilot.pause()
        assert isinstance(app.screen, SetupScreen)

    asyncio.run(drive(KnowQuarryApp("setup", config_path=location, probes=fake), keep))
    assert location.read_bytes() == original

    async def replace(app, pilot):
        await go_to_review(app, pilot)
        await pilot.click("#replace")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)

    asyncio.run(
        drive(KnowQuarryApp("setup", config_path=location, probes=fake), replace)
    )
    assert config.load(location).profile == "ai-engineering"


def test_invalid_config_starts_setup_with_notice(tmp_path):
    location = tmp_path / "config.toml"
    location.write_text("version = 9\n")
    fake, _ = probes()

    async def steps(app, pilot):
        assert isinstance(app.screen, SetupScreen)
        assert "couldn't be read" in text(app, "#notice")

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    assert location.read_text() == "version = 9\n"


def fake_codex(
    tmp_path,
    status_code,
    status_text,
):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "codex"
    script.write_text(
        "#!/bin/sh\n"
        'case "$1 $2" in\n'
        f"  'login status') echo '{status_text}'; exit {status_code};;\n"
        "  *) echo 'codex-cli 9.9.9';;\n"
        "esac\n"
    )
    script.chmod(0o755)
    return bin_dir


def test_codex_detection_classifies_login_without_storing_output(tmp_path, monkeypatch):
    cases = [
        (0, "Logged in using ChatGPT", "chatgpt"),
        (0, "Logged in using an API key - sk-proj-***", "api_key"),
        (1, "Not logged in", "signed_out"),
    ]
    for index, (code, message, expected) in enumerate(cases):
        root = tmp_path / str(index)
        root.mkdir()
        monkeypatch.setenv(
            "PATH", f"{fake_codex(root, code, message)}{os.pathsep}/usr/bin:/bin"
        )
        found = codex.detect()
        assert found == {
            "installed": True,
            "version": "codex-cli 9.9.9",
            "login": expected,
        }
        assert "sk-proj" not in repr(found)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert codex.detect() == {
        "installed": False,
        "version": None,
        "login": "unavailable",
    }


def test_codex_detection_strips_api_keys(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    out = tmp_path / "env.txt"
    script = bin_dir / "codex"
    script.write_text(f"#!/bin/sh\nenv > {out}\necho 'Logged in using ChatGPT'\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin:/bin")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("CODEX_API_KEY", "sk-should-not-leak")
    assert codex.detect()["login"] == "chatgpt"
    assert "sk-should-not-leak" not in out.read_text()


def test_doctor_output_is_backward_compatible(tmp_path):
    result = subprocess.run(
        ["knowquarry", "--workspace", str(tmp_path / "ws"), "doctor"],
        capture_output=True,
        text=True,
        check=True,
    )
    # Additive only: every earlier key keeps its meaning.
    assert set(json.loads(result.stdout)) == {
        "python",
        "workspace_writable",
        "default_runtime",
        "paid_calls",
        "optional_on_path",
        "analysis_engines",
        "youtube",
        "search",
    }
    assert Path(tmp_path / "ws").is_dir()


def test_library_imports_previews_and_opens_one_note(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    # Even saved remote preferences must not turn a preview into a remote call.
    config.save(
        config.Config(workspace=workspace, runtime="codex", model="test-model"),
        location,
    )
    archived = tmp_path / "captions.vtt"
    archived.write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nOffline exercise.\n")
    fake, _ = probes()
    opened = []
    started, release = Event(), Event()
    run_preview = services.analyze_source

    def wait_then_preview(root, request):
        started.set()
        assert release.wait(5)
        return run_preview(root, request)

    monkeypatch.setattr(services, "analyze_source", wait_then_preview)
    monkeypatch.setattr(
        services, "open_note", lambda root, path: opened.append((root, path))
    )

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        assert isinstance(app.screen, LibraryScreen)
        assert "No transcripts" in text(app, "#library-status")
        assert app.screen.query_one("#library-analyze", Button).disabled
        await pilot.click("#library-add")
        await pilot.click("#library-import")
        assert isinstance(app.screen, ImportScreen)
        picker = app.screen.query_one("#file-picker", DirectoryTree)
        picker.post_message(DirectoryTree.FileSelected(picker.root, archived))
        await pilot.pause()
        assert app.screen.query_one("#import-path", Input).value == str(archived)
        app.screen.query_one("#import-title", Input).value = "[bold] example"
        app.screen.query_one("#import-language", Input).value = "en"
        app.screen.query_one("#import-origin", Input).value = "Publisher copy"
        app.screen.query_one("#import-caption", Select).value = "manual"
        await pilot.click("#import-confirm")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        table = app.screen.query_one("#sources", DataTable)
        assert [str(cell) for cell in table.get_row_at(0)] == [
            "en",
            "[bold] example",
            "manual",
            "—",
        ]
        await pilot.click("#library-more")
        await pilot.click("#library-preview")
        try:
            assert await asyncio.to_thread(started.wait, 2)
            assert "Running offline preview" in text(app, "#library-status")
            assert app.screen.query_one("#library-more", Button).disabled
            await pilot.press("escape")
            assert isinstance(app.screen, LibraryScreen)
        finally:
            release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Offline preview ready" in text(app, "#library-status")
        assert str(table.get_row_at(0)[-1]) == "Partial note"
        await pilot.click("#library-open")
        assert isinstance(app.screen, NoteReader)
        await pilot.click("#reader-external")
        await pilot.click("#note-confirm")
        assert len(opened) == 1
        await pilot.press("escape")
        await pilot.press("escape")
        assert isinstance(app.screen, DashboardScreen)
        assert "1 source · 1 recent note" in text(app, "#counts")

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    root, note = opened[0]
    assert root == workspace
    assert "Extracts only" in note.read_text()
    assert json.loads((note.parent / "manifest.json").read_bytes())["runtime"] == "mock"
    assert not (workspace / ".knowquarry").exists()
    (original,) = workspace.glob("sources/local/*/original.vtt")
    assert original.read_bytes() == archived.read_bytes()
    assert (
        json.loads((original.parent / "metadata.json").read_bytes())["origin"]
        == "Publisher copy"
    )


def test_library_import_failure_and_preview_failure_are_visible(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    source = tmp_path / "existing.txt"
    source.write_text("Synthetic transcript.")
    services.import_file(workspace, services.ImportRequest(source))
    fake, _ = probes()

    def fail_preview(_root, _request):
        raise Failure("Runtime timeout")

    monkeypatch.setattr(services, "analyze_source", fail_preview)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.click("#library-add")
        await pilot.click("#library-import")
        await pilot.click("#import-confirm")
        assert "absolute path" in text(app, "#import-error")
        await pilot.press("escape")
        await pilot.click("#library-preview")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Runtime timeout" in text(app, "#library-status")
        assert not app.screen.query_one("#library-preview", Button).disabled
        assert app.screen.query_one("#library-open", Button).disabled

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))


def test_open_note_uses_system_opener_only_for_a_local_archive_path(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "ws"
    existing_workspace(workspace)
    (note,) = workspace.glob("analyses/*/*/learning-notes.md")
    outside = tmp_path / "outside.md"
    outside.write_text("Not an archived note")
    calls = []
    monkeypatch.setattr(services.shutil, "which", lambda program: f"/fake/{program}")
    monkeypatch.setattr(
        services.subprocess, "Popen", lambda argv, **_: calls.append(argv)
    )
    services.open_note(workspace, note)
    assert len(calls) == 1 and calls[0][1:] == [str(note)]
    with pytest.raises(Failure, match="not in this workspace"):
        services.open_note(workspace, outside)
    note.unlink()
    note.symlink_to(outside)
    with pytest.raises(Failure, match="Unsafe workspace path"):
        services.open_note(workspace, note)
    assert len(calls) == 1


def test_markup_like_paths_and_text_render_literally(tmp_path):
    # A workspace path is user data: "[/]" or "[bold]" must not crash or restyle the UI.
    workspace = tmp_path / "notes [/] [bold]x"
    existing_workspace(workspace)
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    fake, _ = probes()

    async def dashboard(app, pilot):
        assert isinstance(app.screen, DashboardScreen)
        assert "notes [/] [bold]x" in text(app, "#settings")

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), dashboard))

    async def review(app, pilot):
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        assert "notes [/] [bold]x" in text(app, "#summary")
        await pilot.click("#save")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmReplace)
        assert "notes [/] [bold]x" in str(
            app.screen.query_one("#before", Static).render()
        )

    asyncio.run(
        drive(KnowQuarryApp("setup", config_path=location, probes=fake), review)
    )


def study_library(tmp_path, provider):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(
        config.Config(
            workspace=workspace,
            runtime=provider,
            model="test-model",
            profile="ai-engineering",
            output_language="zh-CN",
        ),
        location,
    )
    for title in ("Another transcript", "Selected [/] transcript"):
        source = tmp_path / f"{title.replace('/', '_')}.txt"
        source.write_text(title)
        services.import_file(workspace, services.ImportRequest(source, title=title))
    fake, _ = probes()
    return KnowQuarryApp(config_path=location, probes=fake), workspace


def test_library_codex_consent_runs_selected_source_once_and_opens_note(
    tmp_path, monkeypatch
):
    app, workspace = study_library(tmp_path, "codex")
    app.probes = replace(
        app.probes, efforts=lambda _provider, _model: ("low", "medium", "high")
    )
    source_id = services.list_sources(workspace)[1].source_id
    calls, opened = [], []
    started, release = Event(), Event()

    def fake_run(options, profile, _skill, context, timeout, _record):
        calls.append((options, profile, context, timeout))
        started.set()
        assert release.wait(5)
        return {
            "schema_version": 1,
            "source_id": context["source_id"],
            "items": [
                {
                    "section": "Overview",
                    "kind": "explanation",
                    "text": "Study note",
                    "refs": ["s0001"],
                }
            ],
        }

    monkeypatch.setattr(codex, "analyze", fake_run)
    monkeypatch.setattr(services, "open_note", lambda _root, path: opened.append(path))

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        table = app.screen.query_one("#sources", DataTable)
        table.move_cursor(row=1)
        await pilot.click("#library-analyze")
        assert isinstance(app.screen, ConfirmAnalysis)
        details = text(app, "#consent-details")
        assert all(
            value in details
            for value in (
                "Selected [/] transcript",
                "OpenAI via Codex",
                "test-model",
                "ChatGPT",
                "zh-CN",
            )
        )
        assert not calls and not (workspace / ".knowquarry").exists()
        assert app.screen.focused.id == "consent-cancel"
        await app.workers.wait_for_complete()
        assert app.screen.query_one("#analysis-effort", Select).value == "medium"
        await pilot.press("escape")
        assert "No transcript was sent" in text(app, "#library-status")
        assert not calls and not (workspace / ".knowquarry").exists()
        await pilot.pause(0.25)
        await pilot.click("#library-analyze")
        await app.workers.wait_for_complete()
        app.screen.query_one("#analysis-effort", Select).value = "low"
        await pilot.pause()
        assert await pilot.click("#consent-send")
        try:
            assert await asyncio.to_thread(started.wait, 2)
            assert "Running Codex analysis" in text(app, "#library-status")
            assert "elapsed" in text(app, "#library-status")
            assert app.screen.query_one("#library-analyze", Button).disabled
            assert app.screen.query_one("#library-more", Button).disabled
            await pilot.press("ctrl+q")
            assert isinstance(app.screen, LibraryScreen)
        finally:
            release.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Partial note" in text(app, "#library-status")
        assert str(table.get_row_at(1)[-1]) == "Partial note"
        await pilot.click("#library-more")
        await pilot.click("#library-evidence")
        assert isinstance(app.screen, EvidenceScreen)
        await app.workers.wait_for_complete()
        assert "Evidence: s0001" in text(app, "#evidence-body")
        assert '"requested_reasoning_effort": "low"' in text(app, "#evidence-body")
        await pilot.press("escape")
        await pilot.click("#library-open")
        assert isinstance(app.screen, NoteReader)
        await pilot.click("#reader-external")
        await pilot.click("#note-confirm")
        assert len(opened) == 1

    asyncio.run(drive(app, steps, size=(80, 24)))
    ((options, profile, context, timeout),) = calls
    assert options.auth_mode == "chatgpt" and options.model == "test-model"
    assert (
        options.reasoning_effort == "low"
        and options.details()["effective_reasoning_effort"] is None
    )
    assert profile["name"] == "ai-engineering" and profile["output_language"] == "zh-CN"
    assert context["source_id"] == source_id and timeout == 600
    assert context["segments"][0]["text"] == "Selected [/] transcript"
    (note,) = opened
    manifest = json.loads((note.parent / "manifest.json").read_bytes())
    assert manifest["profile"]["output_language"] == "zh-CN"
    assert manifest["source_id"] == source_id
    assert manifest["runtime"] == "codex"


def test_library_claude_requires_budget_and_shows_failure_without_retry(
    tmp_path, monkeypatch
):
    app, workspace = study_library(tmp_path, "claude-code")
    calls = []

    def fake_run(options, _profile, _skill, _context, _timeout, _record):
        calls.append(options)
        raise claude_code.failure(ErrorCode.TIMEOUT, "Runtime timeout.")

    monkeypatch.setattr(claude_code, "analyze", fake_run)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.click("#library-analyze")
        details = text(app, "#consent-details")
        assert "Anthropic via Claude Code" in details and "billed" in details
        budget = app.screen.query_one("#analysis-budget", Input)
        for value in ("", "nan", "inf", "-1"):
            budget.value = value
            await pilot.click("#consent-send")
            assert "positive, finite" in text(app, "#consent-error")
            assert not calls and not (workspace / ".knowquarry").exists()
            await pilot.pause(0.25)
        await pilot.click("#consent-cancel")
        assert not calls
        await pilot.pause(0.25)
        await pilot.click("#library-analyze")
        budget = app.screen.query_one("#analysis-budget", Input)
        assert budget.value == ""
        budget.value = "0.25"
        await pilot.click("#consent-send")
        await app.workers.wait_for_complete()
        await pilot.pause()
        status = text(app, "#library-status")
        assert "Runtime timeout" in status and "Private diagnostics" in status
        assert not app.screen.query_one("#library-analyze", Button).disabled
        assert app.screen.query_one("#library-open", Button).disabled
        assert len(calls) == 1

        # Clicking Analyze again after a failure asks for fresh consent and budget.
        await pilot.click("#library-analyze")
        assert isinstance(app.screen, ConfirmAnalysis)
        assert app.screen.query_one("#analysis-budget", Input).value == ""
        await pilot.press("escape")
        assert len(calls) == 1 and "No transcript was sent" in text(
            app, "#library-status"
        )
        await pilot.pause(0.25)
        await pilot.click("#library-analyze")
        app.screen.query_one("#analysis-budget", Input).value = "0.50"
        await pilot.click("#consent-send")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Runtime timeout" in text(app, "#library-status")

    asyncio.run(drive(app, steps))
    assert [(options.budget_usd, options.model) for options in calls] == [
        (0.25, "test-model"),
        (0.50, "test-model"),
    ]
    assert len(list(workspace.glob(".knowquarry/claude-code/*/run.json"))) == 2
    assert not (workspace / "analyses").exists()


def queue_app(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(
        config.Config(workspace=workspace, runtime="codex", model="test-model"),
        location,
    )
    fake, _ = probes()
    return KnowQuarryApp(config_path=location, probes=fake), workspace


def make_queue(tmp_path, workspace, rows):
    entries = []
    sources = {}
    for title, profile, day in rows:
        if title not in sources:
            transcript = tmp_path / f"source-{len(sources)}.txt"
            transcript.write_text(title)
            sources[title] = services.import_file(
                workspace, services.ImportRequest(transcript, title=title)
            )
        entries.append(
            {"source_id": sources[title], "profile": profile, "published_on": day}
        )
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(entries))
    weekly.discover(workspace, SimpleNamespace(catalog=catalog))
    return sources


async def visit_queue(app, pilot):
    await pilot.click("#dashboard-library")
    await pilot.click("#library-more")
    app.screen.query_one("#library-queue").scroll_visible(animate=False, immediate=True)
    await pilot.pause()
    await pilot.click("#library-queue")
    await app.workers.wait_for_complete()
    await pilot.pause()
    assert isinstance(app.screen, QueueScreen)


def test_library_queue_empty_does_not_create_state(tmp_path):
    app, workspace = queue_app(tmp_path)

    async def steps(app, pilot):
        await visit_queue(app, pilot)
        assert "No queued jobs" in text(app, "#queue-summary")
        assert app.screen.query_one("#queue-retry", Button).disabled
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen)

    asyncio.run(drive(app, steps, size=(80, 24)))
    assert not (workspace / "weekly.sqlite3").exists()
    assert not (workspace / ".weekly.lock").exists()


def test_library_queue_shows_failures_opens_notes_and_requeues_offline(
    tmp_path, monkeypatch
):
    app, workspace = queue_app(tmp_path)
    sources = make_queue(
        tmp_path,
        workspace,
        [
            ("Notes [/] example", "general", "2024-01-03"),
            ("Timed out", "general", "2024-01-03"),
            ("Timed out", "ai-engineering", "2024-01-03"),
            ("Unreadable source", "general", "2024-01-03"),
            ("Undated talk", "general", None),
        ],
    )
    real_analyze = weekly.analyze
    opened = []

    def run_offline(root, args):
        assert args.provider == "mock"
        if args.source_id == sources["Timed out"]:
            raise Failure("Runtime timeout")
        if args.source_id == sources["Unreadable source"]:
            raise Failure("Invalid input")
        return real_analyze(root, args)

    def forbid_analysis(*_args):
        raise AssertionError("Requeue must not run analysis")

    monkeypatch.setattr(weekly, "analyze", run_offline)
    weekly.run(
        workspace,
        SimpleNamespace(timezone="UTC", week="2024-W01", timeout=60, limit=30),
    )
    monkeypatch.setattr(weekly, "analyze", forbid_analysis)
    monkeypatch.setattr(codex, "analyze", forbid_analysis)
    monkeypatch.setattr(services, "open_note", lambda _root, path: opened.append(path))

    async def steps(app, pilot):
        await visit_queue(app, pilot)
        table = app.screen.query_one("#queue-jobs", DataTable)
        rows = [list(map(str, table.get_row_at(i))) for i in range(table.row_count)]
        assert table.row_count == 5 and not any("local:" in str(row) for row in rows)
        assert ["Undated talk", "general", "Waiting for date"] in rows
        table.move_cursor(
            row=rows.index(["Notes [/] example", "general", "Partial note"])
        )
        await pilot.pause()
        await pilot.click("#queue-open")
        assert isinstance(app.screen, NoteReader)
        await pilot.click("#reader-external")
        await pilot.click("#note-confirm")
        assert len(opened) == 1 and "Extracts only" in opened[0].read_text()
        await pilot.press("escape")
        assert app.screen.query_one("#queue-retry", Button).disabled
        failed = rows.index(["Unreadable source", "general", "Failed"])
        table.move_cursor(row=failed)
        await pilot.pause()
        assert "invalid or could not be read" in text(app, "#queue-details")
        pending = rows.index(["Timed out", "general", "Waiting to retry"])
        table.move_cursor(row=pending)
        await pilot.pause()
        assert all(
            fragment in text(app, "#queue-details")
            for fragment in (
                "time limit",
                "Attempts: 1",
                "Eligible for the next weekly run",
                "UTC",
            )
        )
        await pilot.click("#queue-retry")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Requeued 2 offline jobs" in text(app, "#queue-message")
        assert table.cursor_row == pending
        assert list(map(str, table.get_row_at(pending))) == [
            "Timed out",
            "general",
            "Queued",
        ]
        assert "Attempts: 0" in text(app, "#queue-details")
        assert str(table.get_row_at(failed)[-1]) == "Failed"

    asyncio.run(drive(app, steps, size=(80, 24)))
    assert not (workspace / ".knowquarry").exists()


def test_library_queue_reads_committed_states_while_weekly_lock_is_held(tmp_path):
    app, workspace = queue_app(tmp_path)
    make_queue(tmp_path, workspace, [("Active talk", "general", "2024-01-03")])

    async def steps(app, pilot):
        await visit_queue(app, pilot)
        table = app.screen.query_one("#queue-jobs", DataTable)
        assert str(table.get_row_at(0)[-1]) == "Running (recorded)"
        assert "after an interruption" in text(app, "#queue-details")
        with db:
            db.execute("UPDATE jobs SET state = 'failed', error = 'timeout'")
        # The view picks up committed changes without waiting for the writer lock.
        for _ in range(10):
            await pilot.pause(0.5)
            if str(table.get_row_at(0)[-1]) == "Failed":
                break
        assert str(table.get_row_at(0)[-1]) == "Failed"
        await pilot.click("#queue-retry")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Another weekly command is active" in text(app, "#queue-message")
        assert str(table.get_row_at(0)[-1]) == "Failed"
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen)

    with weekly.workspace_state(workspace) as db:
        with db:
            db.execute("UPDATE jobs SET state = 'running', attempts = 1")
        asyncio.run(drive(app, steps))


def test_queue_will_not_open_a_note_associated_with_another_source(tmp_path):
    _, workspace = queue_app(tmp_path)
    rows = [(title, "general", "2024-01-03") for title in ("First", "Second")]
    sources = make_queue(tmp_path, workspace, rows)
    weekly.run(
        workspace,
        SimpleNamespace(timezone="UTC", week="2024-W01", timeout=60, limit=30),
    )
    first, second = sorted(services.queue_jobs(workspace), key=lambda job: job.title)
    assert first.note and second.note
    with weekly.workspace_state(workspace) as db, db:
        db.execute(
            "UPDATE jobs SET note = ? WHERE source_id = ?",
            (str(second.note.relative_to(workspace)), sources["First"]),
        )
    first, second = sorted(services.queue_jobs(workspace), key=lambda job: job.title)
    assert first.note is None and first.note_missing
    assert second.note is not None


def test_library_fetches_youtube_subtitles_without_analysis(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(
        config.Config(workspace=workspace, runtime="codex", model="test-model"),
        location,
    )
    fake, _ = probes()
    requests = []
    started = Event()
    body = b"WEBVTT\n\n00:00.000 --> 00:01.000\nFetched line.\n"

    def fake_acquire(root, request, cancel=None):
        requests.append(request)
        if request.url.endswith("blocked0000"):
            raise youtube.AcquisitionError(youtube.Code.BOT_CHECK, "Bot check.")
        if request.url.endswith("cancel00000"):
            started.set()
            assert cancel.wait(5)
            raise youtube.AcquisitionError(youtube.Code.CANCELLED, "Canceled.")
        stored = archive.store(
            root.resolve(),
            body,
            {
                "origin": youtube.watch_url("fetched0000"),
                "format": ".vtt",
                "title": "Fetched [talk]",
                "language": "en",
                "caption_type": "auto",
            },
        )
        return {
            **stored,
            "title": "Fetched [talk]",
            "caption_type": "auto",
            "language": "en",
            "already_archived": False,
        }

    def forbid(*_args, **_kwargs):
        raise AssertionError("acquisition must not start an analysis")

    monkeypatch.setattr(services, "acquire_video", fake_acquire)
    monkeypatch.setattr(services, "analyze_source", forbid)
    monkeypatch.setattr(codex, "analyze", forbid)

    async def fill(app, pilot, url):
        app.screen.query_one("#acquire-url", Input).value = url
        await pilot.click("#acquire-confirm")
        # Textual ignores repeat presses during a button's 0.2 s press animation.
        await pilot.pause(0.25)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.click("#library-add")
        await pilot.click("#library-youtube")
        assert isinstance(app.screen, AcquireScreen)
        assert "permission" in text(app, "#acquire-notice")
        await fill(app, pilot, "https://example.com/watch?v=fetched0000")
        assert "invalid_url" in text(app, "#acquire-error") and not requests
        await fill(app, pilot, "https://youtu.be/blocked0000")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, AcquireScreen)
        assert "Bot check" in text(app, "#acquire-error")
        assert not app.screen.query_one("#acquire-confirm", Button).disabled
        await fill(app, pilot, "cancel00000")
        assert await asyncio.to_thread(started.wait, 2)
        assert app.screen.query_one("#acquire-confirm", Button).disabled
        await pilot.press("escape")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        assert "No subtitles were fetched" in text(app, "#library-status")
        await pilot.click("#library-add")
        await pilot.click("#library-youtube")
        await fill(app, pilot, "fetched0000")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        status = text(app, "#library-status")
        assert "automatic subtitles for Fetched [talk]" in status
        assert "Nothing was sent" in status
        table = app.screen.query_one("#sources", DataTable)
        assert [str(c) for c in table.get_row_at(0)][:3] == [
            "en",
            "Fetched [talk]",
            "auto",
        ]

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    assert [r.url for r in requests] == [
        "https://youtu.be/blocked0000",
        "cancel00000",
        "fetched0000",
    ]
    assert not (workspace / "analyses").exists()


MISSING = youtube.Tooling()
PLAN = install.Plan("yt-dlp", ("/fake/uv", "tool", "install", "yt-dlp[default]"))
YOUTUBE_CHECKS = [
    Check("yt-dlp (optional)", "info", "Not found on PATH", "Install yt-dlp yourself."),
]


def installer(outcome=None, run=None):
    """Fake install probes: yt-dlp is missing until a confirmed run succeeds."""
    state = {"tooling": MISSING, "runs": []}

    def fake_run(plan, on_line, cancel):
        state["runs"].append(plan)
        if run is not None:
            return run(on_line, cancel)
        on_line("Resolved 12 packages")
        on_line("Installed 1 executable: yt-dlp")
        state["tooling"] = READY
        return 0

    def verify(plan, code):
        if outcome is not None:
            return outcome
        return install.Outcome(True, "yt-dlp 2026.12.12 is installed and ready.", READY)

    def plan(tooling):
        return None if tooling.installed else PLAN

    return state, {
        "youtube": lambda: state["tooling"],
        "install_plan": plan,
        "install_run": fake_run,
        "install_verify": verify,
    }


async def settle(app, pilot):
    await pilot.pause(0.25)
    await app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.parametrize("size", [(60, 20), (120, 50)])
def test_wizard_offers_confirmed_install_and_saves_youtube_preference(tmp_path, size):
    from dataclasses import replace

    from knowquarry.tools_ui import ConfirmInstall, YouTubeSetupScreen

    location = tmp_path / "config.toml"
    state, fakes = installer()
    verifying, finish = Event(), Event()
    verify = fakes["install_verify"]

    def pause_verification(plan, code):
        verifying.set()
        assert finish.wait(5)
        return verify(plan, code)

    base, _ = probes()
    fake = replace(base, **(fakes | {"install_verify": pause_verification}))

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        while app.screen.query_one("#steps").current != "youtube":
            await next_step(app, pilot)
        assert not app.screen.query_one("#youtube-setup").display
        app.screen.query_one("#youtube-enabled", Select).value = True
        await pilot.pause()
        setup = app.screen.query_one("#youtube-setup", Button)
        assert str(setup.label) == "Install yt-dlp" and setup.region.width >= 14
        await pilot.click("#youtube-setup")
        await settle(app, pilot)
        assert isinstance(app.screen, YouTubeSetupScreen)
        assert "Not found on PATH" in text(app, "#yt-status")
        assert app.screen.query_one("#yt-install").display
        await pilot.click("#yt-install")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmInstall)
        assert PLAN.command in text(app, "#install-command")
        assert "/fake/uv tool install 'yt-dlp[default]'" in text(
            app, "#install-command"
        )
        await pilot.click("#install-decline")
        await pilot.pause()
        assert "Nothing was installed" in text(app, "#yt-result")
        assert not state["runs"]
        await pilot.click("#yt-install")
        await pilot.pause()
        await pilot.click("#install-accept")
        try:
            assert await asyncio.to_thread(verifying.wait, 2)
            assert "Verifying" in text(app, "#yt-result")
            assert app.screen.query_one("#yt-close", Button).disabled
            assert not app.screen.query_one("#yt-recheck").display
        finally:
            finish.set()
        await settle(app, pilot)
        assert state["runs"] == [PLAN]
        assert "YouTube support is ready" in text(app, "#yt-result")
        assert not app.screen.query_one("#yt-log").display
        log = "\n".join(app.screen.query_one("#yt-log").lines)
        assert "$ /fake/uv tool install 'yt-dlp[default]'" in log
        assert "Installed 1 executable: yt-dlp" in log and "Verifying" not in log
        assert not app.screen.query_one("#yt-install").display  # Never offered twice.
        assert not app.screen.query_one("#yt-recheck").display
        assert str(app.screen.query_one("#yt-close", Button).label) == "Continue setup"
        await pilot.click("#yt-close")
        await pilot.pause()
        assert isinstance(app.screen, SetupScreen)
        assert "YouTube support is ready (yt-dlp 2026.12.12)" in text(
            app, "#youtube-status"
        )
        await next_step(app, pilot)
        assert "YouTube          On" in text(app, "#summary")
        await pilot.click("#save")
        await settle(app, pilot)

    asyncio.run(
        drive(KnowQuarryApp(config_path=location, probes=fake), steps, size=size)
    )
    assert config.load(location).youtube is True


def test_dashboard_youtube_setup_reports_failure_and_cancel(tmp_path):
    from dataclasses import replace

    from knowquarry.tools_ui import YouTubeSetupScreen

    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace, youtube=True), location)
    failed = install.Outcome(False, "The installation failed (exit code 2).", MISSING)
    state, fakes = installer(outcome=failed)
    base, _ = probes()
    checks = lambda: (base.checks()[0] + YOUTUBE_CHECKS, base.checks()[1])
    fake = replace(base, checks=checks, **fakes)

    def wait_for_cancel(on_line, cancel):
        on_line("Downloading…")
        assert cancel.wait(5)
        raise install.Cancelled("Installation canceled.")

    async def steps(app, pilot):
        assert "Install yt-dlp" in text(app, "#health")
        assert "yt-dlp (optional)" in text(app, "#health")
        await pilot.press("y")
        await settle(app, pilot)
        assert isinstance(app.screen, YouTubeSetupScreen)
        await pilot.click("#yt-install")
        await pilot.pause()
        await pilot.click("#install-accept")
        await settle(app, pilot)
        result = text(app, "#yt-result")
        assert "exit code 2" in result and "ready" not in result
        assert app.screen.query_one(
            "#yt-install"
        ).display  # Still missing: offer again.
        fakes_cancel = installer(run=wait_for_cancel)[1]
        app.probes = replace(app.probes, install_run=fakes_cancel["install_run"])
        await pilot.click("#yt-install")
        await pilot.pause()
        await pilot.click("#install-accept")
        await pilot.pause(0.3)
        assert app.screen.query_one("#yt-close").disabled
        await pilot.click("#yt-cancel")
        await settle(app, pilot)
        assert "canceled" in text(app, "#yt-result")
        assert not app.screen.query_one("#yt-close").disabled
        await pilot.click("#yt-close")
        await settle(app, pilot)
        assert isinstance(app.screen, DashboardScreen)

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))
    assert len(state["runs"]) == 1


def test_youtube_rows_stay_quiet_on_the_dashboard_until_enabled(tmp_path):
    from dataclasses import replace

    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    base, _ = probes()
    stale = [Check("yt-dlp", "warning", "2026.01.01, 350 days old", "Update it.")]
    fake = replace(base, checks=lambda: (base.checks()[0] + stale, base.checks()[1]))

    async def steps(app, pilot):
        assert text(app, "#health") == "Everything needed is in place."

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))


def test_library_youtube_entry_opens_setup_when_yt_dlp_is_missing(tmp_path):
    from dataclasses import replace

    from knowquarry.tools_ui import YouTubeSetupScreen

    workspace = tmp_path / "ws"
    workspace.mkdir()
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    base, _ = probes(tools=MISSING)
    fake = replace(base, install_plan=lambda _tooling: None)  # No uv on this computer.

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.click("#library-add")
        await pilot.click("#library-youtube")
        await settle(app, pilot)
        assert isinstance(app.screen, YouTubeSetupScreen)
        assert not app.screen.query_one("#yt-install").display
        assert "uv isn't available" in text(app, "#yt-result")
        await pilot.click("#yt-manual-toggle")
        assert "uv tool install 'yt-dlp[default]'" in text(app, "#yt-manual")
        await pilot.click("#yt-close")
        await settle(app, pilot)
        assert isinstance(app.screen, LibraryScreen)
        assert "needs yt-dlp" in text(app, "#library-status")

    asyncio.run(drive(KnowQuarryApp(config_path=location, probes=fake), steps))


def test_model_picker_fallback_and_custom_validation(tmp_path):
    fake, _ = probes(models=())

    async def steps(app, pilot):
        await next_step(app, pilot)
        app.screen.query_one("#workspace-path", Input).value = str(tmp_path / "ws")
        await next_step(app, pilot)
        await next_step(app, pilot)
        choice = app.screen.query_one("#model-choice", Select)
        custom = app.screen.query_one("#model-name", Input)
        assert choice.value == "" and not custom.display
        choice.value = "gpt-6.2-sol"  # Documented fallback without a catalog.
        choice.value = ":custom"
        await pilot.pause()
        assert custom.display
        custom.value = "not a model!"
        await next_step(app, pilot)
        assert "valid custom model" in text(app, "#error")
        custom.value = "account-model-v2"
        await pilot.pause()
        assert not text(app, "#error")
        await next_step(app, pilot)
        assert app.screen.query_one("#steps").current == "profile"
        assert app.screen.model() == "account-model-v2"

    asyncio.run(
        drive(
            KnowQuarryApp(config_path=tmp_path / "config.toml", probes=fake),
            steps,
            size=(60, 20),
        )
    )


def test_codex_catalog_uses_documented_rpc_without_starting_a_turn(
    tmp_path, monkeypatch
):
    script = tmp_path / "codex"
    script.write_text(
        f"#!{sys.executable}\n"
        + """
import json, os, sys
assert sys.argv[1] == "app-server"
assert "OPENAI_API_KEY" not in os.environ and "CODEX_API_KEY" not in os.environ
read = lambda: json.loads(sys.stdin.readline())
first = read()
assert first["method"] == "initialize"
print(json.dumps({"id": first["id"], "result": {}}), flush=True)
assert read()["method"] == "initialized"
query = read()
assert query["method"] == "model/list" and query["params"]["includeHidden"] is False
print(json.dumps({"id": query["id"], "result": {"data": [
    {"model": "supported-1", "hidden": False}, {"model": "hidden-1", "hidden": True},
    {"model": "bad slug"}, {"model": "supported-1"},
]}}), flush=True)
"""
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-only")
    assert codex.list_models() == ["supported-1"]


def test_note_chooser_remembers_editor_and_can_copy_or_reveal(tmp_path, monkeypatch):
    # Force the settings summary to wrap regardless of the runner's temp path.
    workspace = tmp_path / ("long-workspace-" * 12) / "workspace [test]"
    workspace.mkdir(parents=True)
    transcript = tmp_path / "sample.txt"
    transcript.write_text("Synthetic transcript.")
    sid = services.import_file(workspace, services.ImportRequest(transcript))
    note = services.analyze_source(
        workspace, services.AnalysisRequest(sid, "general", 10)
    )
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=workspace), location)
    fake, _ = probes()
    calls = []
    monkeypatch.setattr(
        services,
        "_note_command",
        lambda editor: {
            "cursor": ["/Applications/Cursor editor"],
            "system": ["/fake/open"],
        }.get(editor),
    )
    monkeypatch.setattr(services, "_launch_note_command", calls.append)

    async def steps(app, pilot):
        assert await pilot.click("#dashboard-library")
        assert isinstance(app.screen, LibraryScreen)
        await pilot.click("#library-open")
        assert isinstance(app.screen, NoteReader)
        await pilot.click("#reader-external")
        assert isinstance(app.screen, OpenNoteScreen) and not calls
        await pilot.click("#note-copy")
        assert app.clipboard == str(note.path) and not calls
        app.screen.query_one("#note-editor", Select).value = "cursor"
        app.screen.query_one("#note-remember", Checkbox).value = True
        await pilot.click("#note-confirm")
        await pilot.pause(0.25)
        assert isinstance(app.screen, NoteReader)
        await pilot.press("escape")
        assert str(note.path) not in text(app, "#library-status")
        assert config.load(location).note_editor == "cursor"
        assert calls == [["/Applications/Cursor editor", str(note.path)]]
        await pilot.click("#library-open")
        assert isinstance(app.screen, NoteReader)
        await pilot.click("#reader-external")
        assert app.screen.query_one("#note-editor", Select).value == "cursor"
        await pilot.click("#note-reveal")
        expected = (
            ["-R", str(note.path)]
            if sys.platform == "darwin"
            else [str(note.path.parent)]
        )
        assert calls[-1] == ["/fake/open", *expected]

    asyncio.run(
        drive(KnowQuarryApp(config_path=location, probes=fake), steps, size=(60, 20))
    )


def test_provider_default_options_do_not_change_cli_auth_or_budget():
    for module, budget in ((codex, None), (claude_code, 1.0)):
        req = services.AnalysisRequest(
            "local:example",
            "general",
            60,
            allow_remote=True,
            use_provider_default=True,
            max_budget_usd=budget,
        )
        options = module.Options.from_args(req)
        assert options.details()["requested_model"] is None
        if module is codex:
            argv = options.argv(
                "codex", Path("/work"), Path("/schema"), Path("/result"), "prompt"
            )
            assert "--model" not in argv and 'forced_login_method="chatgpt"' in argv
        else:
            argv = options.argv("claude", "prompt")
            assert argv[argv.index("--model") + 1] == "default"
            assert "--max-budget-usd" in argv


def test_install_does_not_report_ready_when_ejs_is_missing(tmp_path):
    from dataclasses import replace

    from knowquarry.tools_ui import YouTubeSetupScreen

    base, _ = probes()
    state, fakes = installer(
        outcome=install.Outcome(True, "yt-dlp installed", replace(READY, ejs=None))
    )
    location = tmp_path / "config.toml"
    config.save(config.Config(workspace=tmp_path, youtube=True), location)

    async def steps(app, pilot):
        await pilot.press("y")
        await settle(app, pilot)
        assert isinstance(app.screen, YouTubeSetupScreen)
        await pilot.click("#yt-install")
        await pilot.click("#install-accept")
        await settle(app, pilot)
        assert state["runs"] == [PLAN]
        assert "need attention" in text(app, "#yt-result")
        assert "yt-dlp EJS: Not reported" in text(app, "#yt-status")
        assert app.screen.query_one("#yt-recheck").display
        assert not app.screen.query_one("#yt-install").display

    asyncio.run(
        drive(
            KnowQuarryApp(config_path=location, probes=replace(base, **fakes)),
            steps,
            size=(80, 24),
        )
    )


def test_subscription_management_from_dashboard(tmp_path, monkeypatch):
    app, workspace = queue_app(tmp_path)
    monkeypatch.setattr(youtube, "require_tooling", never)

    async def steps(app, pilot):
        await pilot.click("#dashboard-subscriptions")
        assert isinstance(app.screen, SubscriptionsScreen)
        assert app.screen.query_one("#subscriptions-scan", Button).disabled
        await pilot.click("#subscriptions-add")
        assert isinstance(app.screen, SubscriptionForm)
        form = app.screen
        await pilot.click("#subscription-save")
        assert "channel" in text(app, "#subscription-error").lower()
        await pilot.pause(0.25)
        form.query_one("#subscription-url", Input).value = "@Example"
        form.query_one("#subscription-lookback", Select).value = 14
        form.query_one("#subtitle-choice", Select).value = "other"
        form.query_one("#subtitle-other", Input).value = "fr"
        form.query_one("#subscription-min", Input).value = "45"
        form.query_one("#subscription-max", Input).value = "15"
        await pilot.click("#subscription-save")
        assert "Minimum duration" in text(app, "#subscription-error")
        await pilot.pause(0.25)
        form.query_one("#subscription-max", Input).value = "60"
        form.query_one("#subscription-shorts", Select).value = False
        form.query_one("#subscription-live", Select).value = False
        await pilot.click("#subscription-save")
        assert "Subscription saved" in text(app, "#subscriptions-status")
        [row] = collection.subscriptions(workspace)
        assert row["url"].endswith("/@example")
        assert row["preferences"] == {
            "lookback_days": 14,
            "language": "fr",
            "min_duration": 45,
            "max_duration": 60,
            "exclude_shorts": False,
            "exclude_live": False,
        }
        await pilot.click("#subscriptions-edit")
        assert app.screen.query_one("#subscription-url", Input).disabled
        assert app.screen.query_one("#subtitle-other", Input).value == "fr"
        app.screen.query_one("#subscription-enabled", Select).value = False
        await pilot.click("#subscription-save")
        assert app.screen.query_one("#subscriptions-scan", Button).disabled
        app.screen.query_one("#scan-scope", Select).value = "one"
        await pilot.pause()
        await pilot.click("#subscriptions-scan")
        assert "paused; this run only" in text(app, "#collect-scope")
        await pilot.press("escape")
        await pilot.click("#subscriptions-remove")
        await pilot.click("#keep-subscription")
        assert len(collection.subscriptions(workspace)) == 1
        await pilot.pause(0.25)
        await pilot.click("#subscriptions-remove")
        await pilot.click("#remove-subscription")
        assert "were kept" in text(app, "#subscriptions-status")
        assert not collection.subscriptions(workspace)

    asyncio.run(drive(app, steps, size=(72, 24)))


def test_subscription_collection_cancel_keeps_transcript_readable(
    tmp_path, monkeypatch
):
    app, workspace = queue_app(tmp_path)
    collection.subscribe(workspace, "@first", collection.Preferences())
    collection.subscribe(workspace, "@paused", collection.Preferences(), enabled=False)
    [first, _] = collection.subscriptions(workspace)
    captions = tmp_path / "captions.vtt"
    captions.write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nCollected caption text.\n")
    calls = []
    checking = Event()
    owner = "UC" + "Z" * 22

    def list_uploads(_tooling, channel, _limit, _cancel, **_options):
        calls.append(channel)
        return (
            owner,
            [{"id": vid, "kind": "video"} for vid in ("video000001", "video000002")],
            True,
        )

    def collect_video(root, vid, _tooling, cancel, now, check, *, on_request):
        calls.append(vid)
        on_request("checked")
        if vid == "video000002":
            checking.set()
            assert cancel.wait(10)
            raise youtube.AcquisitionError(youtube.Code.CANCELLED, "Canceled.")
        assert (
            check(
                {
                    "id": vid,
                    "channel_id": owner,
                    "live_status": "not_live",
                    "upload_date": now.strftime("%Y%m%d"),
                }
            )
            == "en"
        )
        on_request("subtitle_requests")
        return {
            "source_id": services.import_file(
                root, services.ImportRequest(captions, title="Collected talk")
            )
        }

    monkeypatch.setattr(youtube, "require_tooling", lambda: READY)
    monkeypatch.setattr(youtube, "list_uploads", list_uploads)
    monkeypatch.setattr(youtube, "collect_video", collect_video)
    monkeypatch.setattr(services, "analyze_source", never)

    async def steps(app, pilot):
        await pilot.click("#dashboard-subscriptions")
        await pilot.click("#subscriptions-scan")
        assert isinstance(app.screen, CollectionScreen)
        assert "@first" in text(app, "#collect-scope") and "@paused" not in text(
            app, "#collect-scope"
        )
        assert not calls
        await pilot.press("escape")
        assert not calls and isinstance(app.screen, SubscriptionsScreen)
        await pilot.pause(0.25)
        await pilot.click("#subscriptions-scan")
        await pilot.click("#collect-start")
        assert await asyncio.to_thread(checking.wait, 2)
        assert "elapsed" in text(app, "#collect-stage") and "%" not in text(
            app, "#collect-stage"
        )
        assert "Entries enumerated this run: 2" in text(app, "#collect-summary")
        assert "Newly collected: 1" in text(app, "#collect-summary")
        assert "Verified in-window videos: 1" in text(app, "#collect-summary")
        await pilot.press("escape", "ctrl+q")
        assert isinstance(app.screen, CollectionScreen) and app.screen.busy
        await pilot.click("#collect-cancel")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "canceled" in text(app, "#collect-stage")
        assert "Potentially recent candidates still to check: 1" in text(
            app, "#collect-summary"
        )
        assert app.screen.query_one("#collect-continue", Button).display
        await pilot.click("#collect-library")
        assert isinstance(app.screen, LibraryScreen)
        assert app.screen.query_one("#sources", DataTable).row_count == 1
        await pilot.click("#library-read")
        assert isinstance(app.screen, TranscriptReader)
        await app.workers.wait_for_complete()
        assert (
            "Collected caption text."
            in app.screen.query_one("#reading-transcript", TextArea).text
        )

    asyncio.run(drive(app, steps))
    assert calls == [first["url"], "video000001", "video000002"]
    assert not (workspace / "analyses").exists()


def test_subscription_collection_selected_channel_reports_rate_limit(
    tmp_path, monkeypatch
):
    app, workspace = queue_app(tmp_path)
    collection.subscribe(workspace, "@other", collection.Preferences())
    selected = collection.subscribe(workspace, "@selected", collection.Preferences())
    requested = []

    def blocked(_tooling, url, _limit, _cancel, **_options):
        requested.append(url)
        raise youtube.AcquisitionError(youtube.Code.RATE_LIMITED, "Try later.")

    monkeypatch.setattr(youtube, "require_tooling", lambda: READY)
    monkeypatch.setattr(youtube, "list_uploads", blocked)
    monkeypatch.setattr(youtube, "collect_video", never)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.click("#library-add")
        await pilot.click("#library-subscriptions")
        app.screen.query_one(DataTable).move_cursor(row=1)
        app.screen.query_one("#scan-scope", Select).value = "one"
        await pilot.pause()
        await pilot.click("#subscriptions-scan")
        assert "@selected" in text(app, "#collect-scope") and "@other" not in text(
            app, "#collect-scope"
        )
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Collection blocked" in text(app, "#collect-stage")
        assert "rate-limiting" in text(app, "#collect-summary")
        assert "Incomplete listings: 1" in text(app, "#collect-summary")
        assert not app.screen.query_one("#collect-continue", Button).display
        await pilot.click("#collect-library")
        assert isinstance(app.screen, LibraryScreen)
        await pilot.press("escape")
        assert isinstance(app.screen, DashboardScreen)

    asyncio.run(drive(app, steps))
    assert requested == [selected["url"]]


def test_continue_recent_and_history_each_require_confirmation(tmp_path, monkeypatch):
    app, workspace = queue_app(tmp_path)
    row = collection.subscribe(workspace, "@example", collection.Preferences())
    calls = []
    owner = "UC" + "Z" * 22

    def list_uploads(_tooling, channel, _limit, _cancel, **_options):
        calls.append(channel)
        return (
            owner,
            [
                {"id": "video000001", "kind": "video"},
                {"id": "video000002", "kind": "video"},
                {"id": "video000003", "kind": "video", "approx_timestamp": 1},
            ],
            True,
        )

    def collect_video(_root, vid, _tooling, _cancel, now, check, *, on_request):
        calls.append(vid)
        on_request("checked")
        return check({"id": vid, "channel_id": owner})

    monkeypatch.setattr(collection, "INITIAL_CHECKS", 1)
    monkeypatch.setattr(youtube, "require_tooling", lambda: READY)
    monkeypatch.setattr(youtube, "list_uploads", list_uploads)
    monkeypatch.setattr(youtube, "collect_video", collect_video)

    async def steps(app, pilot):
        await pilot.click("#dashboard-subscriptions")
        await pilot.click("#subscriptions-scan")
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "recent candidates remain" in text(app, "#collect-stage")
        assert "Historical candidates awaiting optional verification: 1" in text(
            app, "#collect-summary"
        )
        await pilot.click("#collect-continue")
        assert "without another channel listing" in text(app, "#collect-scope")
        assert calls == [row["url"], "video000001"]
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Bounded scan completed" in text(app, "#collect-stage")
        assert "No new subtitles collected in this bounded scan" in text(
            app, "#collect-summary"
        )
        assert "No new uploads" not in text(app, "#collect-summary")
        await pilot.click("#collect-back")
        await pilot.click("#subscriptions-history")
        assert "not exhaustive" in text(app, "#collect-scope")
        assert calls == [row["url"], "video000001", "video000002"]
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        assert "History verification pass finished" in text(app, "#collect-stage")
        assert "Historical candidates awaiting optional verification: 1" in text(
            app, "#collect-summary"
        )

    asyncio.run(drive(app, steps, size=(72, 24)))
    assert calls == [row["url"], "video000001", "video000002", "video000003"]


def test_collection_refuses_channels_added_after_permission_preview(
    tmp_path, monkeypatch
):
    app, workspace = queue_app(tmp_path)
    collection.subscribe(workspace, "@original", collection.Preferences())
    monkeypatch.setattr(youtube, "require_tooling", never)

    async def steps(app, pilot):
        await pilot.click("#dashboard-subscriptions")
        await pilot.click("#subscriptions-scan")
        assert "@original" in text(app, "#collect-scope")
        collection.subscribe(workspace, "@new", collection.Preferences())
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "scope changed" in text(app, "#collect-summary")
        await pilot.click("#collect-back")
        assert app.screen.query_one(DataTable).row_count == 2

    asyncio.run(drive(app, steps))


def test_subscription_missing_tool_offers_setup_without_installing(
    tmp_path, monkeypatch
):
    app, workspace = queue_app(tmp_path)
    collection.subscribe(workspace, "@example", collection.Preferences())
    monkeypatch.setattr(youtube, "detect", lambda: youtube.Tooling())
    monkeypatch.setattr(youtube, "list_uploads", never)

    async def steps(app, pilot):
        await pilot.click("#dashboard-subscriptions")
        await pilot.click("#subscriptions-scan")
        await pilot.click("#collect-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "yt-dlp was not found" in text(app, "#collect-summary")
        assert app.screen.query_one("#collect-setup", Button).has_focus
        await pilot.click("#collect-setup")
        assert isinstance(app.screen, YouTubeSetupScreen)
        await app.workers.wait_for_complete()

    asyncio.run(drive(app, steps))


def test_library_note_and_batch_deletion_are_confirmed_and_recoverable(tmp_path):
    app, workspace = queue_app(tmp_path)
    first, second, kept = ["A transcript", "B transcript", "C transcript"]
    ids = make_queue(
        tmp_path,
        workspace,
        [(title, "general", "2026-12-17") for title in (first, second, kept)],
    )
    note = services.analyze_source(
        workspace, services.AnalysisRequest(ids[first], "general", 10)
    )
    kept_note = services.analyze_source(
        workspace, services.AnalysisRequest(ids[kept], "general", 10)
    )
    with weekly.workspace_state(workspace) as db, db:
        db.execute(
            "UPDATE jobs SET state='completed', note=? WHERE source_id=?",
            (str(note.path.relative_to(workspace)), ids[first]),
        )

    async def menu(app, pilot, action):
        await pilot.click("#library-more")
        item = app.screen.query_one(f"#library-{action}")
        item.scroll_visible(animate=False, immediate=True)
        await pilot.pause()
        assert await pilot.click(item)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await menu(app, pilot, "delete-note")
        assert note.path.exists()
        await pilot.click("#library-keep")
        assert note.path.exists()
        await menu(app, pilot, "delete-note")
        await pilot.click("#library-confirm-removal")
        assert not note.path.exists()
        assert app.screen.query_one(DataTable).row_count == 3
        assert not any(
            job["source_id"] == ids[first] for job in weekly.snapshot(workspace)
        )
        await menu(app, pilot, "delete-many")
        await pilot.press("space", "down", "space")
        assert app.screen.selected == {ids[first], ids[second]}
        await pilot.click("#library-multi-review")
        assert app.screen.query_one("#library-confirm-removal")
        await pilot.click("#library-confirm-removal")
        assert app.screen.query_one(DataTable).row_count == 1
        assert "Moved to Library Trash" in text(app, "#library-status")

    asyncio.run(drive(app, steps, size=(80, 24)))
    assert kept_note.path.exists()
    assert [job["source_id"] for job in weekly.snapshot(workspace)] == [ids[kept]]
    assert len(list((workspace / ".trash").glob("*/sources/local/*/original.txt"))) == 2
    assert (
        len(list((workspace / ".trash").glob("*/analyses/*/*/learning-notes.md"))) == 1
    )


def test_transcript_reader_full_height_local_navigation_modes_and_restart_of_selection(
    tmp_path, monkeypatch
):
    import socket

    from textual.events import MouseScrollDown
    from textual.widgets import Footer, Header

    from knowquarry import transcript_view
    from knowquarry.transcript_ui import OpenTranscriptScreen

    app, workspace = queue_app(tmp_path)
    archive.store(
        workspace.resolve(),
        b"An unrelated archived source.",
        {"format": ".txt", "title": "A different source"},
    )
    title = "Workshop on robust terminal applications — reading a long archive title in a narrow terminal"
    body = {
        "segments": [
            {
                "startMs": i * 2_500,
                "endMs": i * 2_500 + 2_400,
                "text": f"Caption number {i:04d} in its original words. "
                + ("Unique FIND token. " if i in (232, 706) else "")
                + (
                    "A very long line " + "of detail " * 30 + "which wraps. "
                    if i == 0
                    else ""
                ),
            }
            for i in range(1_050)
        ]
    }
    url = youtube.watch_url("GURwzKssTnk")
    result = archive.store(
        workspace.resolve(),
        json.dumps(body).encode(),
        {
            "format": ".json",
            "title": title,
            "language": "en",
            "caption_type": "auto",
            "video": {
                "channel": "Example Research Workshop",
                "duration_seconds": 2625,
                "url": url,
            },
        },
    )
    saved = Path(result["directory"])
    snapshot = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in saved.iterdir()}
    original_read = transcript_view.read
    loads, opened, commands = [], [], []

    def read_once(root, sid):
        loads.append(sid)
        return original_read(root, sid)

    monkeypatch.setattr(transcript_view, "read", read_once)
    monkeypatch.setattr(services, "analyze_source", never)
    monkeypatch.setattr(services, "acquire_video", never)
    monkeypatch.setattr(youtube, "acquire", never)
    monkeypatch.setattr(socket, "create_connection", never)
    monkeypatch.setattr(app, "open_url", opened.append)
    monkeypatch.setattr(
        services,
        "_note_command",
        lambda editor: ["/fake/open"] if editor == "system" else None,
    )
    monkeypatch.setattr(services, "_launch_note_command", commands.append)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        table = app.screen.query_one(DataTable)
        table.move_cursor(row=1)
        await pilot.pause()
        await pilot.click("#library-read")
        await app.workers.wait_for_complete()
        await pilot.pause()
        reader = app.screen
        assert isinstance(reader, TranscriptReader)
        view = reader.viewport
        heading = reader.query_one("#transcript-title")
        details = reader.query_one("#transcript-details")
        toolbar = reader.query_one("#transcript-actions")
        footer = reader.query_one(Footer)
        assert reader.query_one(Header).region.y == 0 and heading.region.height == 2
        assert "1,050 segments" in text(app, "#transcript-details")
        assert "English" in text(app, "#transcript-details") and "Video 43:45" in text(
            app, "#transcript-details"
        )
        assert (
            view.region.y == details.region.bottom
            and view.region.bottom == toolbar.region.y
        )
        assert footer.region.bottom == 20 and view.region.height >= 8
        assert reader.query_one("#transcript-video").region.right <= 60
        assert (
            max(view.wrapped_document.height, 0) > view.document.line_count
        )  # long lines wrap
        assert (
            view.text.startswith("00:00  Caption number 0000")
            and "s0001" not in view.text
        )
        await pilot.press("down")
        await pilot.pause(0.3)
        assert view.scroll_offset.y > 0
        before = view.scroll_offset.y
        view.post_message(MouseScrollDown(view, 8, 3, 0, 1, 0, False, False, False))
        await pilot.pause(0.3)
        assert view.scroll_offset.y > before
        await pilot.press("pagedown")
        await pilot.pause(0.3)
        assert heading.region.y == 1 and footer.region.bottom == 20
        anchor = reader._anchor()
        await pilot.press("t")
        assert "s0001  00:00:00.000–00:00:02.400" in view.text
        assert view.document.line_count == 1_050 and "\n\n" not in view.text
        assert reader._anchor() == anchor
        await pilot.press("end")
        await pilot.pause(0.3)
        at_end = reader._anchor()
        assert at_end > 1_020
        await pilot.press("pageup", "up")
        await pilot.pause(0.3)
        assert reader._anchor() < at_end
        await pilot.press("home")
        await pilot.pause(0.3)
        assert view.scroll_offset.y == 0
        await pilot.press("ctrl+f")
        assert reader.query_one("#transcript-search", Input).has_focus
        reader.query_one("#transcript-search", Input).value = "unique find TOKEN"
        await pilot.press("enter")
        assert "Match 1 of 2" in text(app, "#transcript-match")
        assert view.selected_text == "Unique FIND token"
        await pilot.press("f3")
        assert "Match 2 of 2" in text(app, "#transcript-match")
        assert view.selection.start[0] == 706
        await pilot.press("shift+f3")
        assert view.selection.start[0] == 232
        await pilot.press("t")
        assert reader.blocks and reader.blocks[0].prefix == "00:00  "
        before_resize = view.region.height
        await pilot.resize_terminal(112, 34)
        await pilot.pause()
        assert view.region.height > before_resize and footer.region.bottom == 34
        await pilot.click("#transcript-video")
        await pilot.click("#transcript-external")
        assert isinstance(app.screen, OpenTranscriptScreen)
        await pilot.click("#note-confirm")
        assert isinstance(app.screen, TranscriptReader)
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen)
        assert (
            table.cursor_row == 1
            and app.screen.selection().source_id == result["source_id"]
        )

    asyncio.run(drive(app, steps, size=(60, 20)))
    assert loads == [result["source_id"]]
    assert commands == [["/fake/open", str(saved / "transcript.md")]]
    assert opened == [url]
    assert snapshot == {
        p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in saved.iterdir()
    }


def test_library_language_and_safe_batch_selection_in_a_narrow_terminal(
    tmp_path, monkeypatch
):
    import socket

    from textual.containers import VerticalScroll

    from knowquarry.library_manage_ui import (
        CheckList,
        ChooseTranscripts,
        ConfirmRemoval,
    )

    app, workspace = queue_app(tmp_path)
    title = "Same long recording title for both language variants — longer than the whole terminal"

    def source(i, language, title=title):
        return archive.store(
            workspace.resolve(),
            f"Synthetic caption number {i}.".encode(),
            {
                "format": ".txt",
                "title": title,
                "language": language,
                "caption_type": "auto",
            },
        )["source_id"]

    ar = [
        source(
            i,
            "ar",
            title
            if i == 0
            else f"Workshop transcript {i:02} — another synthetic title",
        )
        for i in range(24)
    ]
    en = source(24, "en")
    fr = source(25, "fr")
    unknown = source(26, None)

    def bundle(sid, key):
        directory = workspace / "analyses" / sid[6:] / (key * 64)
        archive.publish(
            directory,
            {
                "learning-notes.md": b"Synthetic note",
                "analysis.json": b"{}",
                "manifest.json": b'{"runtime":"offline"}',
                "validation.json": b"{}",
            },
        )
        return directory

    removed_notes = [bundle(ar[0], "a"), bundle(ar[0], "b"), bundle(ar[1], "a")]
    kept_notes = [bundle(en, "c"), bundle(fr, "d")]
    collection.subscribe(workspace.resolve(), "@example", collection.Preferences())
    with weekly.workspace_state(workspace.resolve()) as db, db:
        db.execute("UPDATE subscriptions SET checkpoint='2026-12-17'")

    def snapshot():
        return {
            p.relative_to(workspace): p.read_bytes()
            for p in workspace.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    monkeypatch.setattr(socket, "create_connection", never)
    monkeypatch.setattr(collection, "collect", never)
    monkeypatch.setattr(youtube, "acquire", never)
    monkeypatch.setattr(services, "analyze_source", never)

    async def open_batch(app, pilot):
        await pilot.pause(0.25)
        await pilot.click("#library-more")
        button = app.screen.query_one("#library-delete-many")
        button.scroll_visible(animate=False, immediate=True)
        await pilot.pause()
        assert await pilot.click(button)
        assert isinstance(app.screen, ChooseTranscripts)
        assert app.screen.selected == set()
        return app.screen.query_one("#batch-language", Select)

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        library = app.screen
        table = library.query_one(DataTable)
        language = library.query_one("#library-language", Select)
        assert language.value == "" and table.row_count == 27
        assert [str(table.get_row_at(i)[0]) for i in range(4)] == [
            "ar",
            "en",
            "fr",
            "Unknown",
        ]
        assert str(table.get_row_at(0)[1]).endswith("…")
        assert str(table.get_row_at(0)[1]) == str(table.get_row_at(1)[1])
        for tag, size, label in (
            ("en", 1, "English (1)"),
            ("ar", 24, "Arabic (24)"),
            ("fr", 1, "French (1)"),
            ("und", 1, "Unknown (1)"),
        ):
            language.value = tag
            await pilot.pause()
            assert table.row_count == size
            assert (
                label.replace(" ", "&#160;") in app.export_screenshot()
                or label.replace(" ", "\u00a0") in app.export_screenshot()
            )
        language.value = ""
        await pilot.pause()
        narrow_title = str(table.get_row_at(0)[1])
        await pilot.resize_terminal(92, 24)
        await pilot.pause()
        assert len(str(table.get_row_at(0)[1])) > len(narrow_title)
        await pilot.resize_terminal(60, 20)
        await pilot.pause()
        assert table.max_scroll_x == 0

        choice = await open_batch(app, pilot)
        rows = app.screen.query_one(CheckList)
        assert "[ ] ar" in str(rows.get_option_at_index(0).prompt)
        assert "[ ] en" in str(rows.get_option_at_index(1).prompt)
        choice.value = "ar"
        await pilot.pause()
        await pilot.click("#library-select-visible")
        assert app.screen.selected == set(ar)
        assert "[✓] ar" in str(rows.get_option_at_index(0).prompt)
        choice.value = "en"
        await pilot.pause()
        assert "24 selected · 24 hidden" in text(app, "#batch-count")
        assert await pilot.click(rows, offset=(1, 0))
        assert app.screen.selected == set(ar) | {en}
        await pilot.click("#library-clear-selection")
        assert app.screen.selected == set() and "0 selected" in text(
            app, "#batch-count"
        )
        await pilot.press("escape")
        assert isinstance(app.screen, LibraryScreen) and snapshot() == before

        choice = await open_batch(app, pilot)
        choice.value = "ar"
        await pilot.pause()
        await pilot.click("#library-select-visible")
        choice.value = "en"
        await pilot.pause()
        await pilot.pause(0.25)
        await pilot.click("#library-select-visible")
        await pilot.click("#library-multi-review")
        assert isinstance(app.screen, ConfirmRemoval)
        assert "Transcripts: 25 · Saved analysis bundles: 4" in text(
            app, "#removal-counts"
        )
        detail = text(app, "#removal-detail")
        assert (
            "Arabic (24)" in detail
            and "English (1)" in detail
            and f"en · {title}" in detail
        )
        assert app.screen.query_one("#removal-items", VerticalScroll).max_scroll_y > 0
        assert app.screen.query_one("#library-keep").has_focus
        assert app.screen.query_one("#library-confirm-removal").region.bottom <= 20
        await pilot.press("enter")  # The default keeps items.
        assert isinstance(app.screen, LibraryScreen) and snapshot() == before

        choice = await open_batch(app, pilot)
        choice.value = "ar"
        await pilot.pause()
        await pilot.click("#library-select-visible")
        await pilot.click("#library-multi-review")
        assert "Transcripts: 24 · Saved analysis bundles: 3" in text(
            app, "#removal-counts"
        )
        await pilot.click("#library-confirm-removal")
        assert table.row_count == 3

    asyncio.run(drive(app, steps, size=(60, 20)))
    assert {s.source_id for s in services.list_sources(workspace)} == {en, fr, unknown}
    assert all(not path.exists() for path in removed_notes)
    assert all(path.is_dir() for path in kept_notes)
    assert all(
        (workspace / rel).read_bytes() == data
        for rel, data in before.items()
        if any(key in rel.parts for key in (en[6:], fr[6:], unknown[6:]))
    )
    assert services.list_subscriptions(workspace)[0]["checkpoint"] == "2026-12-17"
    assert (
        len(list((workspace / ".trash").glob("*/analyses/*/*/learning-notes.md"))) == 3
    )


def test_removal_rejects_an_analysis_added_after_review(tmp_path):
    workspace = tmp_path.resolve()
    sid = archive.store(
        workspace,
        b"Transcript to review.",
        {"format": ".txt", "title": "Reviewed", "language": "ar"},
    )["source_id"]
    collection.subscribe(workspace, "@example", collection.Preferences())
    reviewed = services.preview_source_removal(workspace, [sid])
    assert not reviewed[0].analyses
    note = workspace / "analyses" / sid[6:] / ("a" * 64)
    archive.publish(note, {"learning-notes.md": b"New note"})
    state = (workspace / "weekly.sqlite3").read_bytes()
    with pytest.raises(Failure, match="selection changed"):
        services.remove_sources(workspace, [sid], reviewed=reviewed)
    assert services.list_sources(workspace)[0].source_id == sid and note.is_dir()
    assert not (workspace / ".trash").exists()
    assert (workspace / "weekly.sqlite3").read_bytes() == state


def test_library_language_total_follows_the_sources(tmp_path):
    app, workspace = study_library(tmp_path, "mock")

    def label(screen):
        return str(
            screen.query_one("#library-language").query_one("#label", Static).render()
        )

    async def steps(app, pilot):
        await pilot.click("#dashboard-library")
        await pilot.pause()
        library = app.screen
        assert label(library) == "All languages (2)"
        extra = tmp_path / "extra.txt"
        extra.write_text("Extra")
        services.import_file(workspace, services.ImportRequest(extra, title="Extra"))
        library.refresh_sources()
        await pilot.pause()
        assert label(library) == "All languages (3)"
        ids = [source.source_id for source in library.sources]
        services.remove_sources(workspace, ids[:1])
        library.refresh_sources()
        await pilot.pause()
        assert label(library) == "All languages (2)"
        services.remove_sources(workspace, ids[1:])
        library.refresh_sources()
        await pilot.pause()
        assert label(library) == "All languages (0)"
        assert library.query_one("#sources", DataTable).row_count == 0

    asyncio.run(drive(app, steps))


def test_session_workspace_is_used_and_never_saved(tmp_path):
    _, saved_workspace = study_library(tmp_path, "mock")
    location = tmp_path / "config.toml"
    before = location.read_bytes()
    session = tmp_path / "session"
    session.mkdir()
    source = tmp_path / "only.txt"
    source.write_text("Only here")
    services.import_file(session, services.ImportRequest(source, title="Only here"))
    fake, _ = probes()

    async def steps(app, pilot):
        shown = text(app, "#settings")
        assert str(session) in shown and "this session only" in shown
        assert f"Saved workspace: {saved_workspace}" in shown
        assert text(app, "#counts").startswith("1 source")
        await pilot.click("#dashboard-library")
        await pilot.pause()
        assert [item.title for item in app.screen.sources] == ["Only here"]
        await pilot.press("escape")
        assert location.read_bytes() == before

        # Saving other settings keeps the saved workspace, and the session continues.
        await pilot.press("s")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        field = app.screen.query_one("#workspace-path", Input)
        assert field.value == str(saved_workspace)
        assert str(session) in text(app, "#workspace-session")
        while app.screen.query_one("#steps").current != "review":
            await next_step(app, pilot)
        await pilot.click("#save")
        await pilot.pause()
        await pilot.click("#replace")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, DashboardScreen)
        assert config.load(location).workspace == saved_workspace
        assert app.config.workspace == session

    asyncio.run(
        drive(
            KnowQuarryApp(config_path=location, probes=fake, workspace=session), steps
        )
    )


def test_first_run_offers_the_session_workspace(tmp_path):
    session = tmp_path / "session"
    fake, _ = probes()

    async def steps(app, pilot):
        assert isinstance(app.screen, SetupScreen)
        assert app.screen.query_one("#workspace-path", Input).value == str(session)

    asyncio.run(
        drive(
            KnowQuarryApp(
                config_path=tmp_path / "c.toml", probes=fake, workspace=session
            ),
            steps,
        )
    )
    assert not (tmp_path / "c.toml").exists()


def test_run_rejects_an_unsafe_workspace(tmp_path, monkeypatch, capsys):
    from knowquarry import ui

    monkeypatch.setattr(ui.KnowQuarryApp, "run", never)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    file = tmp_path / "file"
    file.write_text("not a folder")
    for path in (link, file):
        assert ui.run("auto", path) == 2
        assert "workspace path" in capsys.readouterr().err
