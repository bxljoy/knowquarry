"""Application services shared by the CLI and the interactive UI.

Plain functions and dataclasses only: no UI framework types cross this boundary.
"""

import json
import os
import platform
import re
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import codex
from .archive import Failure, bounded, inside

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
class WorkspaceSummary:
    path: Path
    state: str  # absent, empty, knowquarry, other, unusable
    sources: int = 0
    notes: list = field(default_factory=list)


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
    claude = shutil.which("claude") is not None
    key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    checks.append(
        Check(
            "Claude Code (optional)",
            "ok" if claude and key else "info",
            ("installed" if claude else "not installed")
            + (", ANTHROPIC_API_KEY set" if key else ", no ANTHROPIC_API_KEY"),
            "Optional and billed per API call. The key is read from the environment only.",
        )
    )
    return checks, found


def _json(path, limit=512_000):
    return json.loads(bounded(path, limit))


def recent_notes(root, limit=10):
    notes = []
    analyses = root / "analyses"
    if analyses.is_symlink() or not analyses.is_dir():
        return notes
    for source in analyses.iterdir():
        if not HEX.fullmatch(source.name):
            continue
        try:
            meta = _json(inside(root, "sources", "local", source.name, "metadata.json"))
            title = meta["title"] if isinstance(meta.get("title"), str) else source.name
        except (Failure, OSError, ValueError, KeyError):
            title = source.name[:12]
        for analysis in source.iterdir():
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


def workspace_summary(path):
    """Describe a candidate workspace without creating or changing anything."""
    path = Path(path).expanduser()
    if not path.is_absolute():
        return WorkspaceSummary(path, "unusable")
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        return WorkspaceSummary(path, "unusable")
    if not path.exists():
        return WorkspaceSummary(path, "absent")
    try:
        names = {entry.name for entry in path.iterdir()}
    except OSError:
        return WorkspaceSummary(path, "unusable")
    if not names:
        return WorkspaceSummary(path, "empty")
    if not names & set(MARKERS):
        return WorkspaceSummary(path, "other")
    # Parent folders may be links (on macOS /var is /private/var); the CLI resolves the same way.
    root = path.resolve()
    local = root / "sources" / "local"
    sources = (
        sum(1 for e in local.iterdir() if HEX.fullmatch(e.name))
        if local.is_dir() and not local.is_symlink()
        else 0
    )
    return WorkspaceSummary(path, "knowquarry", sources, recent_notes(root))


def prepare_workspace(path):
    """Create the workspace directory if needed. Never clears or moves anything."""
    summary = workspace_summary(path)
    if summary.state == "unusable":
        raise Failure("Unsafe or unusable workspace path")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path
