"""What older versions left in a workspace: offline previews and weekly queue jobs.

Version 0.3.0 and earlier could write these. Nothing in the package can any more, so tests
build them here to check that such workspaces stay safe to open.
"""

from pathlib import Path
from types import SimpleNamespace

from knowquarry import analysis, archive, weekly

# SHA-256 of the `mock.py` in v0.3.0. It was part of a preview's identity.
WORKER = "a589bf813dde57e2f8c44306204a88684ae35eafa2e78ab9e9a872c2edceafbd"


def extracts(root, source_id):
    """A valid but incomplete result that only repeats the source."""
    _, rows = archive.load(root, source_id)
    chosen = [rows[i] for i in sorted({0, len(rows) // 2, len(rows) - 1})]
    return {
        "schema_version": 1,
        "source_id": source_id,
        "items": [
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "text": row["text"],
                "refs": [row["id"]],
                "span": [row["id"], row["id"]],
            }
            for row in chosen
        ],
    }


def preview(root, source_id, profile="general"):
    """Store an offline preview exactly as version 0.3.0 did, and return its note."""
    root = Path(root).resolve()
    prepared = analysis.prepare(
        root,
        SimpleNamespace(
            source_id=source_id,
            profile=profile,
            timeout=10,
            provider="mock",
            candidate=None,
        ),
        None,
        None,
    )
    manifest = prepared.manifest | {"worker_sha256": WORKER}
    target = prepared.target.with_name(archive.digest(archive.encode(manifest)))
    candidate = extracts(root, source_id)
    report = analysis.validate(candidate, source_id, prepared.rows)
    archive.publish(
        target,
        {
            "manifest.json": archive.encode(manifest),
            "analysis.json": archive.encode(candidate),
            "validation.json": archive.encode(report),
            "learning-notes.md": analysis.learning_note(
                prepared.meta, candidate, preview=True
            ).encode(),
        },
    )
    return target / "learning-notes.md"


def queue(root, source_ids, *, state="queued", note=None):
    with weekly.workspace_state(root) as db, db:
        for source_id in source_ids:
            db.execute(
                "INSERT INTO jobs (source_id, profile, title, published_on, state, note) "
                "VALUES (?, 'general', 'A queued talk', '2026-12-17', ?, ?)",
                (source_id, state, note and str(note.relative_to(root))),
            )


def jobs(root):
    if not (Path(root) / "weekly.sqlite3").exists():
        return []
    with weekly.workspace_state(root) as db:
        rows = db.execute("SELECT * FROM jobs ORDER BY source_id, profile")
        return [dict(row) for row in rows]
