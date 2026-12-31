"""Application services shared by the CLI and the interactive UI.

Plain functions and dataclasses only: no UI framework types cross this boundary.
"""

import json
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from . import claude_plan, codex, collection, engines, library_data, tags, youtube
from .analysis import analyze
from .archive import (
    NOTES,
    TRANSCRIPTS,
    Failure,
    Unavailable,
    bounded,
    checked_bundle,
    digest,
    entries,
    ingest,
    inside,
    is_folder,
)
from .languages import language_key
from .note_render import clean

HEX = re.compile(r"[0-9a-f]{64}")
MARKERS = ("sources", "analyses", "weekly.sqlite3", "digests")


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # ok, warning, missing or info
    detail: str
    hint: str = ""


@dataclass(frozen=True)
class Note:
    title: str
    path: Path
    coverage: str
    runtime: str
    modified: datetime


@dataclass(frozen=True)
class Source:
    source_id: str
    title: str
    language: str
    caption_type: str
    note: Note | None
    video_id: str | None = None
    channel: str | None = None  # The publisher, when recorded.
    published_on: date | None = None
    tags: tuple[str, ...] = ()  # Filled in by `tags.Tags.join` only.


@dataclass(frozen=True)
class ImportRequest:
    path: Path
    title: str | None = None
    origin: str | None = None
    language: str | None = None
    caption_type: str = "unknown"


@dataclass(frozen=True)
class AnalysisRequest:
    source_id: str
    profile: str
    timeout: float
    provider: str
    model: str | None = None
    output_language: str = "source"
    max_budget_usd: float | None = None
    allow_remote: bool = False
    use_provider_default: bool = False
    reasoning_effort: str | None = None
    cancel: object | None = None  # An optional threading.Event that stops the run.
    candidate: None = field(default=None, init=False)
    auth: None = field(default=None, init=False)  # Interactive Codex uses ChatGPT only.
    allow_paid_api: bool = field(default=False, init=False)


@dataclass(frozen=True)
class AnalysisSettings:
    """How a transcript is analyzed. Reviewed and confirmed before anything is sent."""

    provider: str
    model: str | None
    reasoning_effort: str | None
    profile: str
    output_language: str
    timeout: float
    max_budget_usd: float | None = None  # Only in batches saved up to v0.3.0.

    def request(self, source_id, cancel=None):
        return AnalysisRequest(
            source_id=source_id,
            profile=self.profile,
            timeout=self.timeout,
            provider=self.provider,
            model=self.model,
            output_language=self.output_language,
            max_budget_usd=self.max_budget_usd,
            # Reviews need this to work out identities. Only `run` ever sends anything.
            allow_remote=True,
            use_provider_default=self.model is None,
            reasoning_effort=self.reasoning_effort,
            cancel=cancel,
        )


def analysis_settings(cfg, effort):
    """Settings for one analysis or a new batch, from the saved ones and the chosen effort."""
    return AnalysisSettings(
        provider=cfg.runtime,
        model=cfg.model,
        reasoning_effort=effort or None,
        profile=cfg.profile,
        output_language=cfg.output_language,
        timeout=cfg.timeout_seconds,
    )


@dataclass(frozen=True)
class PublishedNote:
    path: Path
    coverage: str
    runtime: str
    notice: str = ""  # Something to tell the user about the run itself.


@dataclass(frozen=True)
class WorkspaceSummary:
    path: Path
    state: str  # absent, empty, knowquarry, other, unusable
    sources: int = 0
    notes: list = field(default_factory=list)
    problem: str = ""  # Why the counts are missing: part of it can't be read.


def environment_checks():
    """Read-only facts for setup and the dashboard. Never installs or signs in."""
    checks = [Check("Python", "ok", platform.python_version())]
    found = codex.detect()
    if not found["installed"]:
        checks.append(
            Check(
                "Codex CLI",
                "missing",
                "Not found on PATH",
                "Install the official Codex CLI to analyse with your ChatGPT plan.",
            )
        )
    else:
        checks.append(Check("Codex CLI", "ok", found["version"] or "installed"))
        login = {
            "chatgpt": Check("Codex sign-in", "ok", "Signed in with ChatGPT"),
            "api_key": Check(
                "Codex sign-in",
                "warning",
                "Signed in with an API key",
                "KnowQuarry's default uses a ChatGPT sign-in and never bills an API key silently.",
            ),
            "signed_out": Check(
                "Codex sign-in",
                "warning",
                "Not signed in",
                "Sign in with ChatGPT through `codex login`.",
            ),
        }.get(
            found["login"],
            Check("Codex sign-in", "warning", "Could not check the sign-in"),
        )
        checks.append(login)
    claude = claude_plan.detect()
    state = engines.readiness("claude-plan", claude)
    checks.append(
        Check("Claude Code", "ok" if state.ready else "info", state.detail.rstrip("."))
    )
    ag_engine = engines.ENGINES["antigravity"]
    antigravity = {} if ag_engine.unavailable else ag_engine.adapter.detect()
    ag_state = engines.readiness("antigravity", antigravity)
    checks.append(
        Check(
            "Antigravity CLI",
            "ok" if ag_state.ready else "info",
            ag_state.detail.rstrip("."),
        )
    )
    # Also when another engine is used, or when Antigravity is off.
    if left := engines.antigravity.clean_up():
        checks.append(Check("Antigravity copies", "warning", left.rstrip(".")))
    tooling = youtube.detect()
    checks.extend(Check(*row) for row in youtube.checks(tooling))
    return checks, found | {
        "claude-plan": claude,
        "antigravity": antigravity,
        "youtube_tooling": tooling,
    }


def _json(path, limit=512_000):
    return json.loads(bounded(path, limit))


def recent_notes(root, limit=10, *, source_key=None):
    notes = []
    analyses = root / "analyses"
    if not is_folder(analyses, NOTES) or analyses.is_symlink():
        return notes
    folders = (
        entries(analyses, NOTES)
        if source_key is None
        else (inside(analyses, source_key),)
    )
    for source in folders:
        if (
            not HEX.fullmatch(source.name)
            or not is_folder(source, NOTES)
            or source.is_symlink()
        ):
            continue
        try:
            meta = _json(inside(root, "sources", "local", source.name, "metadata.json"))
            title = (
                _plain(meta["title"])
                if isinstance(meta.get("title"), str)
                else source.name
            )
        except (Failure, OSError, ValueError, KeyError):
            title = source.name[:12]
        for analysis in entries(source, NOTES):
            try:
                note = inside(
                    root, "analyses", source.name, analysis.name, "learning-notes.md"
                )
                if not HEX.fullmatch(analysis.name) or not note.is_file():
                    continue
                validation = _json(inside(analysis, "validation.json"))
                manifest = _json(inside(analysis, "manifest.json"))
                notes.append(
                    Note(
                        title=title,
                        path=note,
                        coverage=str(validation.get("coverage", "unknown")),
                        runtime=str(manifest.get("runtime", "unknown")),
                        modified=datetime.fromtimestamp(note.stat().st_mtime, UTC),
                    )
                )
            except (Failure, OSError, ValueError, AttributeError):
                continue
    notes.sort(key=lambda n: n.modified, reverse=True)
    return notes[:limit]


def workspace_root(path):
    try:
        if path.is_symlink():
            raise Failure("Unsafe workspace path")
        root = path.resolve()
        found = root.is_dir()
    except OSError:  # Before Python 3.14, a refusal. Since then, it is not a folder.
        found = False
    if not found:
        raise Failure("Workspace folder is unavailable. Check Settings.")
    return root


@contextmanager
def _subscription_workspace(workspace):
    try:
        yield workspace_root(workspace)
    except (OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        raise Failure(
            "Could not access subscription state. Check workspace access and try again."
        ) from exc


def list_subscriptions(workspace):
    with _subscription_workspace(workspace) as root:
        return collection.subscriptions(root)


def save_subscription(workspace, url, preferences, *, enabled):
    with _subscription_workspace(workspace) as root:
        return collection.subscribe(root, url, preferences, enabled=enabled)


def remove_subscription(workspace, url):
    with _subscription_workspace(workspace) as root:
        return collection.unsubscribe(root, url)


def collect_subtitles(
    workspace, *, url, mode, expected_channels, expected_scopes, cancel, progress
):
    with _subscription_workspace(workspace) as root:
        return collection.collect(
            root,
            url=url,
            expected_channels=expected_channels,
            mode=mode,
            expected_scopes=expected_scopes,
            authorized=True,
            cancel=cancel,
            progress=progress,
        )


def transcript_folder(workspace, source_id):
    return inside(workspace_root(workspace), "sources", "local", _source_key(source_id))


def transcript_path(workspace, source_id):
    folder = transcript_folder(workspace, source_id)
    checked_bundle(folder, "transcript.md")
    return inside(folder, "transcript.md")


def recorded_video_duration(workspace, video):
    """Use a verified acquisition's cached duration if the archive lacks it."""
    vid, channel = video.get("id"), video.get("channel_id")
    if (
        video.get("provider") != "youtube"
        or not isinstance(vid, str)
        or not isinstance(channel, str)
    ):
        return None
    try:
        state = inside(workspace_root(workspace), "weekly.sqlite3")
        if not state.is_file():
            return None
        with closing(
            sqlite3.connect(state.as_uri() + "?mode=ro", uri=True, timeout=0.15)
        ) as db:
            rows = db.execute(
                """SELECT i.facts FROM collection_items AS i JOIN subscriptions AS s ON s.url = i.subscription
                                WHERE i.video_id=? AND s.channel_id=? AND i.state='acquired'""",
                (vid, channel),
            )
            durations = {
                seconds
                for (facts,) in rows
                if type(seconds := json.loads(facts).get("duration")) in (int, float)
                and 0 < seconds < float("inf")
            }
    except (Failure, OSError, sqlite3.Error, ValueError, AttributeError):
        return None  # Optional metadata: an unavailable cache must not block reading.
    return next(iter(durations)) if len(durations) == 1 else None


def list_sources(workspace, *, notes=True):
    root = workspace_root(workspace)
    local = inside(root, "sources", "local")
    folders = entries(local, TRANSCRIPTS)
    if not folders:
        return []
    latest = {}
    found = recent_notes(root, limit=None) if notes else []
    # An old offline preview is shown only where there is no real note.
    for note in sorted(found, key=lambda note: note.runtime == engines.PREVIEW):
        latest.setdefault(note.path.parent.parent.name, note)
    sources = []
    for folder in folders:
        if not HEX.fullmatch(folder.name):
            continue
        source_id = f"local:{folder.name}"
        try:
            raw = bounded(inside(local, folder.name, "metadata.json"))
            checksums = _json(inside(local, folder.name, "checksums.json"))
            meta = json.loads(raw)
            if (
                checksums.get("metadata.json") != digest(raw)
                or meta.get("source_id") != source_id
                or not isinstance(meta.get("title"), str)
            ):
                continue
            language = meta.get("language")
            caption_type = meta.get("caption_type")
            video = meta.get("video") or {}
            if not isinstance(video, dict):
                video = {}
            vid = video.get("id")
            channel = next(
                (
                    value
                    for value in (
                        video.get("channel"),
                        meta.get("publisher"),
                        meta.get("channel"),
                    )
                    if isinstance(value, str) and value.strip()
                ),
                "",
            )
            sources.append(
                Source(
                    source_id,
                    meta["title"],
                    language if isinstance(language, str) else "—",
                    caption_type if caption_type in ("manual", "auto") else "unknown",
                    latest.get(folder.name),
                    vid
                    if video.get("provider") == "youtube"
                    and isinstance(vid, str)
                    and youtube.VIDEO_ID.fullmatch(vid)
                    else None,
                    _plain(channel) or None,
                    _published(video),
                )
            )
        except (Failure, OSError, ValueError, AttributeError):
            continue
    return sorted(
        sources,
        key=lambda source: (
            source.title.casefold(),
            language_key(source.language),
            source.source_id,
        ),
    )


def _plain(text):
    return " ".join(clean(text).split())


def _published(video):
    value = video.get("published_on")
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def unlisted_sources(workspace, listed):
    """How many archived transcripts `list_sources` left out, because they can't be read."""
    local = inside(workspace_root(workspace), "sources", "local")
    known = {source.source_id[6:] for source in listed}
    return sum(
        1
        for folder in entries(local, TRANSCRIPTS)
        if HEX.fullmatch(folder.name) and folder.name not in known
    )


def _living(root):
    """The items that can have tags, and whether that is certainly all of them."""
    try:
        if not inside(root, "sources", "local").is_dir():
            return set(), False
        sources = list_sources(root, notes=False)
        # An unreadable transcript could be another language of any video.
        complete = not unlisted_sources(root, sources)
    except (Failure, OSError, RuntimeError):
        return set(), False
    return {tags.item_of(source) for source in sources}, complete


def library_tags(workspace):
    return tags.read(workspace_root(workspace))


def change_tags(workspace, sources, add=(), remove=(), *, listed=()):
    """`listed` is what the caller already shows, so that it needn't be read again."""
    root = workspace_root(workspace)
    tags.change(
        root,
        map(tags.item_of, sources),
        add,
        remove,
        known={tags.item_of(source) for source in listed},
        living=lambda: _living(root),
    )


def rename_tag(workspace, old, new, *, merge=False, listed=()):
    root = workspace_root(workspace)
    return tags.rename(
        root,
        old,
        new,
        merge=merge,
        known={tags.item_of(source) for source in listed},
        living=lambda: _living(root),
    )


def import_file(workspace, request: ImportRequest):
    return ingest(workspace_root(workspace), request)["source_id"]


def acquire_video(workspace, request: youtube.Request, cancel=None):
    """Fetch one YouTube video's subtitles into the Library. Never starts an analysis."""
    return youtube.acquire(workspace_root(workspace), request, cancel=cancel)


def analyze_source(workspace, request: AnalysisRequest):
    outcome = analyze(workspace_root(workspace), request)
    return PublishedNote(
        Path(outcome["directory"]) / "learning-notes.md",
        outcome["coverage"],
        outcome["runtime"],
        outcome.get("notice", ""),
    )


def note_path(workspace, path):
    root = workspace_root(workspace)
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        raise Failure("Note is not in this workspace") from None
    if (
        len(parts) != 4
        or parts[0] != "analyses"
        or any(not HEX.fullmatch(part) for part in parts[1:3])
        or parts[3] != "learning-notes.md"
        or not inside(root, *parts).is_file()
    ):
        raise Failure("Archived note is unavailable")
    return path


EDITOR_APPS = {"cursor": ("Cursor", "cursor"), "vscode": ("Visual Studio Code", "code")}


def _note_command(editor):
    if editor == "system":
        command = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
        return [command] if command else None
    if editor not in EDITOR_APPS:
        return None
    name, cli = EDITOR_APPS[editor]
    if sys.platform == "darwin":
        opener = shutil.which("open")
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            bundle = folder / f"{name}.app"
            if opener and bundle.is_dir():
                return [opener, "-a", str(bundle)]
    command = shutil.which(cli)
    return [command] if command else None


def note_editors():
    return [("System default", "system")] + [
        (name, editor)
        for editor, (name, _cli) in EDITOR_APPS.items()
        if _note_command(editor)
    ]


def _launch_note_command(argv):
    subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _open_markdown(path, editor):
    command = _note_command(editor)
    if not command:
        raise Failure(
            "That Markdown opener isn't available. Choose another or copy the path."
        )
    _launch_note_command([*command, str(path)])


def open_note(workspace, path, editor="system"):
    _open_markdown(note_path(workspace, path), editor)


def open_transcript(workspace, source_id, editor="system"):
    _open_markdown(transcript_path(workspace, source_id), editor)


def _reveal_markdown(path):
    command = _note_command("system")
    if not command:
        raise Failure("No system file browser found. Copy the path instead.")
    args = ["-R", str(path)] if sys.platform == "darwin" else [str(path.parent)]
    _launch_note_command([*command, *args])


def reveal_note(workspace, path):
    _reveal_markdown(note_path(workspace, path))


def reveal_transcript(workspace, source_id):
    _reveal_markdown(transcript_path(workspace, source_id))


def _source_key(source_id):
    if not source_id.startswith("local:") or not HEX.fullmatch(source_id[6:]):
        raise Failure("Invalid source ID.")
    return source_id[6:]


def reveal_source(workspace, source_id):
    directory = inside(
        workspace_root(workspace), "sources", "local", _source_key(source_id)
    )
    command = _note_command("system")
    if not directory.is_dir() or not command:
        raise Failure("No source folder or system file browser is available.")
    _launch_note_command([*command, str(directory)])


def preview_source_removal(workspace, source_ids):
    ids = tuple(source_ids)
    for sid in ids:
        _source_key(sid)
    try:
        return library_data.preview_removal(workspace_root(workspace), ids)
    except (OSError, ValueError, AttributeError) as exc:
        raise Failure("Could not verify the selected archives for deletion.") from exc


def remove_sources(workspace, source_ids, *, reviewed=None):
    ids = tuple(source_ids)
    for sid in ids:
        _source_key(sid)
    root = workspace_root(workspace)
    trash = library_data.move_to_trash(root, source_ids=ids, reviewed=reviewed)
    try:
        tags.forget(root, ids, living=lambda: _living(root))
    except Failure:
        # The deletion is done. Leftover tags match nothing and go at the next change.
        pass
    return trash


def source_notes(workspace, source_id):
    return recent_notes(
        workspace_root(workspace), limit=None, source_key=_source_key(source_id)
    )


def remove_note(workspace, path):
    return library_data.move_to_trash(
        workspace_root(workspace), note=note_path(workspace, path)
    )


def workspace_summary(path):
    """Describe a candidate workspace without creating or changing anything."""
    path = Path(path).expanduser()
    if not path.is_absolute():
        return WorkspaceSummary(path, "unusable")
    try:
        if path.is_symlink():
            return WorkspaceSummary(path, "unusable")
        names = {entry.name for entry in path.iterdir()}
    except FileNotFoundError:
        return WorkspaceSummary(path, "absent")
    except OSError:  # Not a folder, or no access.
        return WorkspaceSummary(path, "unusable")
    if not names:
        return WorkspaceSummary(path, "empty")
    if not names & set(MARKERS):
        return WorkspaceSummary(path, "other")
    # Parent folders may be links (on macOS /var is /private/var); the CLI resolves the same way.
    root = path.resolve()
    local = root / "sources" / "local"
    try:
        listed = [] if local.is_symlink() else entries(local, TRANSCRIPTS)
        sources = sum(1 for e in listed if HEX.fullmatch(e.name))
        return WorkspaceSummary(path, "knowquarry", sources, recent_notes(root))
    except (Failure, OSError) as exc:
        problem = str(exc if isinstance(exc, Failure) else Unavailable(TRANSCRIPTS))
        return WorkspaceSummary(path, "knowquarry", problem=problem)


def prepare_workspace(path):
    """Create the workspace directory if needed. Never clears or moves anything."""
    summary = workspace_summary(path)
    if summary.state == "unusable":
        raise Failure("Unsafe or unusable workspace path")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path
