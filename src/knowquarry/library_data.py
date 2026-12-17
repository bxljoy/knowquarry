"""Recoverable, reference-aware removal of local archive bundles."""

import json
import sqlite3
import tempfile
from pathlib import Path

from . import weekly
from .archive import Failure, checked_bundle, encode, inside
from .runtime import RuntimeFailure, exclusive_run


def move_to_trash(root, *, source_ids=(), note=None):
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
            return _move(root, db, source_ids, note)
    except RuntimeFailure as exc:
        raise Failure(str(exc)) from None
    except (OSError, sqlite3.Error, ValueError, AttributeError) as exc:
        raise Failure(
            "Could not finish moving items to Library Trash. Check the workspace and its .trash folder."
        ) from exc


def _move(root, db, source_ids, note):
    paths = []
    for sid in source_ids:
        source = inside(root, "sources", "local", sid[6:])
        if not source.is_dir():
            raise Failure(
                "A selected transcript is no longer available. Refresh the Library."
            )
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
        analyses = inside(root, "analyses", sid[6:])
        if analyses.exists():
            paths.append(analyses)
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
