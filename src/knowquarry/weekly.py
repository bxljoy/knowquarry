"""Local discovery, SQLite queue and deterministic weekly digests."""

import fcntl
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .analysis import Settings, analyze
from .archive import Failure, bounded, inside, load, plain

STATES = ("queued", "running", "retry_pending", "partial", "completed", "failed")
MAX_ATTEMPTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    source_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    title TEXT NOT NULL,
    published_on TEXT,
    state TEXT NOT NULL DEFAULT 'queued'
      CHECK (state IN ('queued', 'running', 'retry_pending', 'partial', 'completed', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    retry_after INTEGER,
    error TEXT,
    note TEXT,
    PRIMARY KEY (source_id, profile)
)
"""


@contextmanager
def workspace_state(root):
    # Hold the OS lock across analysis and publication. The kernel releases it on exit.
    with inside(root, ".weekly.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure(
                "Another weekly command is active in this workspace"
            ) from None
        with closing(sqlite3.connect(inside(root, "weekly.sqlite3"))) as db:
            db.row_factory = sqlite3.Row
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                with db:
                    db.execute("BEGIN")
                    db.execute(SCHEMA)
                    db.execute("PRAGMA user_version = 1")
            elif version not in (1, 2, 3):
                raise Failure("Unsupported weekly database schema")
            yield db


def calendar_today(zone):
    try:
        return datetime.now(ZoneInfo(zone)).date()
    except (ValueError, ZoneInfoNotFoundError):
        raise Failure(
            "Unknown timezone. Supply an IANA timezone such as Europe/Stockholm"
        ) from None


def week_range(value, today):
    if value is None:
        year, week, _ = today.isocalendar()
        value = f"{year:04}-W{week:02}"
    if not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", value):
        raise Failure("Use an ISO week of the form YYYY-Www")
    try:
        start = date.fromisocalendar(int(value[:4]), int(value[-2:]), 1)
        return value, start.isoformat(), (start + timedelta(days=6)).isoformat()
    except (ValueError, OverflowError):
        raise Failure("Invalid ISO week") from None


def publication_date(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
    ):
        raise Failure("Published date must be YYYY-MM-DD or null")
    return date.fromisoformat(value).isoformat()


def discover(root, args):
    entries = json.loads(bounded(args.catalog))
    if not isinstance(entries, list):
        raise Failure("Catalog must be an array of local sources")
    records = []
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not {"source_id"} <= entry.keys()
            or entry.keys() - {"source_id", "profile", "published_on"}
        ):
            raise Failure("Invalid catalog entry")
        profile = Settings(entry.get("profile", "general"), 10).profile
        day = publication_date(entry.get("published_on"))
        source_id = entry["source_id"]
        meta, _ = load(root, source_id)
        records.append((source_id, profile, meta["title"], day))

    added = dated = unchanged = 0
    with workspace_state(root) as db, db:
        for source_id, profile, title, day in records:
            known = db.execute(
                "SELECT published_on FROM jobs WHERE source_id = ? AND published_on IS NOT NULL LIMIT 1",
                (source_id,),
            ).fetchone()
            if known and day is not None and known["published_on"] != day:
                raise Failure(
                    "Catalog publication date conflicts with an existing entry"
                )
            effective_day = known["published_on"] if known else day
            resolved = 0
            if effective_day is not None:
                resolved = db.execute(
                    "UPDATE jobs SET published_on = ? WHERE source_id = ? AND published_on IS NULL",
                    (effective_day, source_id),
                ).rowcount
                dated += resolved
            inserted = db.execute(
                """INSERT INTO jobs (source_id, profile, title, published_on) VALUES (?, ?, ?, ?)
                   ON CONFLICT (source_id, profile) DO NOTHING""",
                (source_id, profile, title, effective_day),
            ).rowcount
            added += inserted
            unchanged += not (inserted or resolved)
    return {"added": added, "dates_resolved": dated, "unchanged": unchanged}


def read_jobs(db):
    rows = db.execute("SELECT * FROM jobs ORDER BY published_on, source_id, profile")
    return [dict(row) for row in rows]


def status(root, _args):
    with workspace_state(root) as db:
        return {"jobs": read_jobs(db)}


def snapshot(root):
    """Read committed state without creating a queue or taking the weekly writer lock."""
    path = inside(root, "weekly.sqlite3")
    if not path.exists():
        return []
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.15)
    ) as db:
        db.row_factory = sqlite3.Row
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:  # No committed queue schema yet.
            return []
        if version not in (1, 2, 3):
            raise Failure("Unsupported weekly database schema")
        return read_jobs(db)


def retry(root, args):
    return {"requeued": requeue(root, args.source_id)}


def requeue(root, source_id):
    if source_id is not None and not re.fullmatch(r"local:[0-9a-f]{64}", source_id):
        raise Failure("Invalid source ID")
    with workspace_state(root) as db, db:
        result = db.execute(
            """UPDATE jobs SET state = 'queued', attempts = 0, retry_after = NULL, error = NULL
               WHERE state IN ('failed', 'retry_pending') AND (? IS NULL OR source_id = ?)""",
            (source_id, source_id),
        )
        return result.rowcount


def job_note_path(root, source_id, note):
    source = re.fullmatch(r"local:([0-9a-f]{64})", source_id)
    if not source or not re.fullmatch(
        rf"analyses/{source[1]}/[0-9a-f]{{64}}/learning-notes\.md", note
    ):
        raise Failure("Invalid note path in weekly database")
    return inside(root, *note.split("/"))


def finish_job(root, db, job, timeout):
    key = (job["source_id"], job["profile"])
    # A running row left by a dead process keeps the same attempt number.
    attempt = job["attempts"] + (job["state"] != "running")
    with db:
        db.execute(
            """UPDATE jobs SET state = 'running', attempts = ?, retry_after = NULL, error = NULL
               WHERE source_id = ? AND profile = ?""",
            (attempt, *key),
        )

    note = error = retry_after = None
    try:
        outcome = analyze(
            root,
            SimpleNamespace(
                source_id=key[0],
                profile=key[1],
                timeout=timeout,
                provider="mock",
                candidate=None,
            ),
        )
        note = str((Path(outcome["directory"]) / "learning-notes.md").relative_to(root))
        state = "partial" if outcome["coverage"] == "partial" else "completed"
    except Failure as exc:
        # Only known transient failures retry automatically. Keep raw exceptions out of the DB.
        error = {
            "Runtime timeout": "timeout",
            "Mock runtime failed": "runtime_failed",
            "Analysis input too large, no truncation performed": "oversized_input",
        }.get(str(exc), "invalid_or_unavailable_input")
        state = "failed"
        if error == "timeout" and attempt < MAX_ATTEMPTS:
            state = "retry_pending"
            retry_after = int(datetime.now(UTC).timestamp()) + 30 * 2 ** (attempt - 1)
    except (OSError, ValueError, KeyError, TypeError):
        state, error = "failed", "invalid_or_unavailable_input"

    with db:
        db.execute(
            """UPDATE jobs SET state = ?, note = ?, error = ?, retry_after = ?
               WHERE source_id = ? AND profile = ?""",
            (state, note, error, retry_after, *key),
        )
    return state


def run(root, args):
    today = calendar_today(args.timezone)
    week, start, end = week_range(args.week, today)
    Settings("general", args.timeout)
    if not 1 <= args.limit <= 100:
        raise Failure("Run limit must be between 1 and 100")
    now = int(datetime.now(UTC).timestamp())
    from_day = start if args.week else "0001-01-01"
    through_day = min(end, today.isoformat()) if args.week else today.isoformat()
    with workspace_state(root) as db:
        rows = db.execute(
            """SELECT * FROM jobs WHERE published_on BETWEEN ? AND ?
               AND (state IN ('queued', 'running') OR (state = 'retry_pending' AND retry_after <= ?))
               ORDER BY (state = 'running') DESC, (state = 'retry_pending') DESC,
                        published_on, source_id, profile""",
            (from_day, through_day, now),
        ).fetchall()
        counts = Counter(
            finish_job(root, db, job, args.timeout) for job in rows[: args.limit]
        )
        result = write_digest(root, db, week, start, end)
    return {
        "processed": sum(counts.values()),
        "outcomes": dict(counts),
        "eligible_deferred": max(0, len(rows) - args.limit),
        "digest": result,
    }


def digest_week(root, args):
    week, start, end = week_range(args.week, calendar_today(args.timezone))
    with workspace_state(root) as db:
        return write_digest(root, db, week, start, end)


def write_digest(root, db, week, start, end):
    rows = db.execute(
        """SELECT * FROM jobs WHERE published_on BETWEEN ? AND ?
           ORDER BY published_on, source_id, profile""",
        (start, end),
    ).fetchall()
    unresolved = db.execute(
        "SELECT count(*) FROM jobs WHERE published_on IS NULL"
    ).fetchone()[0]
    counts = Counter(row["state"] for row in rows)
    lines = [
        f"# Weekly reading index {week}",
        "",
        f"Publication dates {start} through {end}, inclusive.",
        "",
        f"{len(rows)} dated jobs · "
        + " · ".join(f"{counts[state]} {state}" for state in STATES),
        f"Unresolved publication dates across the workspace · {unresolved}",
        "",
        (
            "Entries are ordered by publication date. Mock extracts offer a reading preview. "
            "Review partial notes against the original source."
        ),
        "",
    ]
    if not rows:
        lines.append("No entries for this week.")
    for row in rows:
        title = plain(row["title"])
        note = row["note"]
        if note:
            if job_note_path(root, row["source_id"], note).is_file():
                title = f"[{title}](../{note})"
            else:
                title += " (note file missing)"
        detail = f" · {row['error']}" if row["error"] else ""
        lines.append(
            f"- {row['published_on']} · {title} · {plain(row['profile'])} · {row['state']}{detail}"
        )
    body = "\n".join(lines) + "\n"

    target = inside(root, "digests", week + ".md")
    target.parent.mkdir(exist_ok=True)
    revision = 1
    if target.exists():
        header, _, previous = target.read_text().partition("\n")
        match = re.fullmatch(
            r"<!-- knowquarry revision ([0-9]+) generated \S+ -->", header
        )
        if not match:
            raise Failure("Existing digest has an unrecognized revision header")
        revision = int(match[1])
        if previous == body:
            return {"path": str(target), "revision": revision, "changed": False}
        revision += 1
    rendered = f"<!-- knowquarry revision {revision} generated {datetime.now(UTC).isoformat()} -->\n{body}"
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        pending = Path(tmp) / target.name
        pending.write_text(rendered, encoding="utf-8")
        os.replace(pending, target)
    return {"path": str(target), "revision": revision, "changed": True}
