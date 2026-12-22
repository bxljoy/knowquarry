"""Recoverable, reference-aware removal of local archive bundles."""

import json
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import weekly
from .archive import (
    NOTES,
    TRANSCRIPTS,
    Failure,
    checked_bundle,
    digest,
    encode,
    entries,
    inside,
    is_folder,
)


@dataclass(frozen=True)
class RemovalItem:
    source_id: str
    title: str
    language: str | None
    fingerprint: str
    analyses: tuple[str, ...]


def preview_removal(root, source_ids):
    items = []
    for sid in dict.fromkeys(source_ids):
        source = inside(root, "sources", "local", sid[6:])
        if not is_folder(source, TRANSCRIPTS):
            raise Failure(
                "A selected transcript is no longer available. Refresh the Library."
            )
        raw = checked_bundle(source, "metadata.json")["metadata.json"]
        meta = json.loads(raw)
        if meta.get("source_id") != sid or not isinstance(meta.get("title"), str):
            raise Failure(
                "Could not verify a selected transcript. No items were moved."
            )
        group = inside(root, "analyses", sid[6:])
        # Notes that can't be seen would be left behind, so a refusal stops the deletion.
        bundles = tuple(
            item.name
            for item in entries(group, NOTES)
            if len(item.name) == 64
            and all(c in "0123456789abcdef" for c in item.name)
            and is_folder(inside(group, item.name), NOTES)
        )
        language = meta.get("language")
        items.append(
            RemovalItem(
                sid,
                meta["title"],
                language if isinstance(language, str) else None,
                digest(raw),
                bundles,
            )
        )
    return tuple(items)


from .runtime import RuntimeFailure, exclusive_run


def move_to_trash(root, *, source_ids=(), note=None, reviewed=None):
    # Callers validate and resolve source IDs and notes before taking writer locks.
    source_ids = tuple(dict.fromkeys(source_ids))
    if bool(source_ids) == bool(note):
        raise Failure("Choose transcripts or one learning note to remove.")
    try:
        with (
            exclusive_run(
                root,
                "Library",
                ".acquisition.lock",
                "Wait for subtitle collection to finish.",
            ),
            weekly.workspace_state(root) as db,
            exclusive_run(root, "Library", message="Wait for analysis to finish."),
        ):
            return _move(root, db, source_ids, note, reviewed)
    except RuntimeFailure as exc:
        raise Failure(str(exc)) from None
    except (OSError, sqlite3.Error, ValueError, AttributeError) as exc:
        raise Failure(
            "Could not finish moving items to Library Trash. Check the workspace and its .trash folder."
        ) from exc


def _move(root, db, source_ids, note, reviewed):
    paths = []
    planned = preview_removal(root, source_ids)
    if reviewed is not None and planned != reviewed:
        raise Failure(
            "The deletion selection changed. Review it again; nothing was moved."
        )
    for item in planned:
        sid = item.source_id
        source = inside(root, "sources", "local", sid[6:])
        if db.execute("PRAGMA user_version").fetchone()[0] >= 2:
            linked = {
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT video_id FROM collection_items WHERE source_id=?",
                    (sid,),
                )
            }
            if linked:
                meta = json.loads(
                    checked_bundle(source, "metadata.json")["metadata.json"]
                )
                original_video = (meta.get("video") or {}).get("id")
                if linked - {original_video}:
                    raise Failure(
                        "A selected transcript is shared with another video or a local import. It was kept unchanged."
                    )
        paths.append(source)
        paths.extend(
            inside(root, "analyses", sid[6:], bundle) for bundle in item.analyses
        )
    if note:
        if not note.is_file():
            raise Failure("The selected learning note is no longer available.")
        paths.append(note.parent)
    trash = inside(root, ".trash")
    trash.mkdir(mode=0o700, exist_ok=True)
    batch = Path(tempfile.mkdtemp(prefix="library-", dir=trash))
    # Mirror the workspace paths; these folders can be recovered as complete bundles.
    (batch / "removal.json").write_bytes(
        encode({"moved": [str(path.relative_to(root)) for path in paths]})
    )
    moved = []
    try:
        with db:
            db.execute("BEGIN")
            if note:
                db.execute(
                    "DELETE FROM jobs WHERE source_id=? AND note=?",
                    (f"local:{note.parent.parent.name}", str(note.relative_to(root))),
                )
            else:
                if db.execute("PRAGMA user_version").fetchone()[0] >= 2:
                    db.executemany(
                        "UPDATE collection_items SET state='pending', reason=NULL, source_id=NULL WHERE source_id=?",
                        ((sid,) for sid in source_ids),
                    )
                db.executemany(
                    "DELETE FROM jobs WHERE source_id=?", ((sid,) for sid in source_ids)
                )
            for path in paths:
                target = batch / path.relative_to(root)
                target.parent.mkdir(parents=True, exist_ok=True)
                path.rename(target)
                moved.append((path, target))
    except BaseException:
        for path, target in reversed(moved):
            target.rename(path)
        raise
    return batch
