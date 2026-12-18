"""User-initiated channel discovery and subtitle collection. Never calls a model."""

import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from time import sleep

from . import archive, weekly, youtube
from .archive import Failure
from .runtime import RuntimeFailure, exclusive_run

SCAN_LIMIT = 2000
BATCH_SIZE = 30
BATCH_PAUSE = 1
RECENT_SCAN_LIMIT = 100
SCAN_REUSE = timedelta(minutes=15)
OVERLAP = timedelta(days=2)
SCHEMA = """
BEGIN;
CREATE TABLE subscriptions (
    url TEXT PRIMARY KEY, preferences TEXT NOT NULL, channel_id TEXT,
    checkpoint TEXT, enabled INTEGER NOT NULL
);
CREATE TABLE collection_items (
    subscription TEXT NOT NULL, video_id TEXT NOT NULL, facts TEXT NOT NULL,
    cutoff TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', reason TEXT,
    source_id TEXT, PRIMARY KEY (subscription, video_id)
);
CREATE INDEX collection_video ON collection_items (video_id, state);
PRAGMA user_version = 2;
COMMIT;
"""


@dataclass(frozen=True)
class Preferences:
    lookback_days: int = 30
    language: str | None = youtube.DEFAULT_LANGUAGE  # None explicitly means original.
    min_duration: int | None = None
    max_duration: int | None = None
    exclude_shorts: bool = True
    exclude_live: bool = True

    def __post_init__(self):
        if self.lookback_days not in (7, 14, 30):
            raise Failure("Choose an initial lookback of 7, 14, or 30 days.")
        for value in (self.min_duration, self.max_duration):
            if value is not None and (type(value) is not int or value < 0):
                raise Failure("Duration bounds must be nonnegative seconds.")
        if (
            self.min_duration is not None
            and self.max_duration is not None
            and self.min_duration > self.max_duration
        ):
            raise Failure("Minimum duration cannot exceed maximum duration.")
        object.__setattr__(self, "language", youtube.subtitle_language(self.language))


def _migrate(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 1:
        db.executescript(SCHEMA)
        version = 2
    if version == 2:
        with db:
            db.execute("BEGIN")
            db.execute("ALTER TABLE subscriptions ADD COLUMN last_scan_at TEXT")
            db.execute(
                "ALTER TABLE subscriptions ADD COLUMN last_scan_complete INTEGER"
            )
            db.execute("ALTER TABLE subscriptions ADD COLUMN scan_from TEXT")
            db.execute("PRAGMA user_version = 3")


def subscribe(
    root, url, preferences: Preferences, enabled=True, *, preserve_language=False
):
    url = youtube.channel_url(url)
    with weekly.workspace_state(root) as db:
        _migrate(db)
        with db:
            previous = db.execute(
                "SELECT preferences FROM subscriptions WHERE url = ?", (url,)
            ).fetchone()
            if previous and preserve_language:
                preferences = replace(
                    preferences, language=json.loads(previous[0])["language"]
                )
            config = json.dumps(asdict(preferences), sort_keys=True)
            db.execute(
                """INSERT INTO subscriptions (url, preferences, enabled) VALUES (?, ?, ?)
                       ON CONFLICT(url) DO UPDATE SET preferences=excluded.preferences, enabled=excluded.enabled""",
                (url, config, enabled),
            )
            if previous and previous[0] != config:
                # Reconsider formerly filtered/unavailable entries under the new preferences.
                db.execute(
                    "UPDATE collection_items SET state='pending', reason=NULL WHERE subscription=? AND state != 'acquired'",
                    (url,),
                )
    return {"url": url, "enabled": enabled, **asdict(preferences)}


def subscriptions(root):
    with weekly.workspace_state(root) as db:
        _migrate(db)
        return [
            dict(row)
            | {
                "preferences": json.loads(row["preferences"]),
                "enabled": bool(row["enabled"]),
            }
            for row in db.execute("SELECT * FROM subscriptions ORDER BY url")
        ]


def unsubscribe(root, url):
    url = youtube.channel_url(url)
    with weekly.workspace_state(root) as db:
        _migrate(db)
        with db:
            removed = db.execute(
                "DELETE FROM subscriptions WHERE url=?", (url,)
            ).rowcount
            db.execute("DELETE FROM collection_items WHERE subscription=?", (url,))
    return {"removed": bool(removed)}


def _day(now):
    return now.astimezone(UTC).date()


def _cutoff(subscription, prefs, today):
    first = today - timedelta(days=prefs.lookback_days - 1)
    cutoff = (
        first
        if subscription["checkpoint"] is None
        else date.fromisoformat(subscription["checkpoint"]) - OVERLAP
    )
    previous = subscription["scan_from"]
    return min(cutoff.isoformat(), previous) if previous else cutoff.isoformat()


def _scan(db, sub, prefs, tooling, now, cancel, *, recent):
    channel = sub["channel_id"] or sub["url"]
    today = _day(now)
    cap = min(SCAN_LIMIT, RECENT_SCAN_LIMIT) if recent else SCAN_LIMIT
    owner, rows, complete = youtube.list_uploads(tooling, channel, cap, cancel)
    if sub["channel_id"] is not None and sub["channel_id"] != owner:
        raise youtube.AcquisitionError(
            youtube.Code.ACCESS_DENIED,
            "The channel identity changed. Collection stopped.",
        )
    cutoff = _cutoff(sub, prefs, today)
    with db:
        for row in rows:
            db.execute(
                """INSERT INTO collection_items(subscription, video_id, facts, cutoff) VALUES (?, ?, ?, ?)
                       ON CONFLICT(subscription, video_id) DO UPDATE SET
                       facts=json_patch(CASE WHEN collection_items.reason = 'live_or_upcoming'
                         THEN json_remove(collection_items.facts, '$.live_status') ELSE collection_items.facts END, excluded.facts)
                       WHERE collection_items.state != 'acquired'""",
                (
                    sub["url"],
                    row["id"],
                    json.dumps(
                        {key: value for key, value in row.items() if value is not None}
                    ),
                    cutoff,
                ),
            )
        if not (cancel and cancel.is_set()):
            db.execute(
                """UPDATE subscriptions SET channel_id=?, checkpoint=CASE WHEN ? THEN ? ELSE checkpoint END,
                   last_scan_at=?, last_scan_complete=?, scan_from=? WHERE url=?""",
                (
                    owner,
                    complete,
                    today.isoformat(),
                    now.isoformat(),
                    complete,
                    None if complete else cutoff,
                    sub["url"],
                ),
            )
    return owner, rows, complete


def _decision(facts, prefs, cutoff, *, final=False):
    """Return a disposition only when a filter decides or final metadata is insufficient."""
    kind = facts.get("kind")
    live = facts.get("live_status")
    duration = facts.get("duration")
    published = facts.get("published_on")
    if prefs.exclude_shorts and kind == "short":
        return "excluded", "short"
    if prefs.exclude_live and live in ("is_live", "is_upcoming", "post_live"):
        return "excluded", "live_or_upcoming"
    if published is not None and published < cutoff:
        return "excluded", "outside_window"
    has_duration = type(duration) in (float, int) and 0 <= duration < float("inf")
    if has_duration and (
        (prefs.min_duration is not None and duration < prefs.min_duration)
        or (prefs.max_duration is not None and duration > prefs.max_duration)
    ):
        return "excluded", "duration"
    if not final:
        return None
    if published is None:
        return "review", "publication_date_unknown"
    if prefs.exclude_shorts and kind not in ("short", "video"):
        return "review", "shorts_status_unknown"
    if prefs.exclude_live and live not in ("not_live", "was_live"):
        return "review", "live_status_unknown"
    if not has_duration and (
        prefs.min_duration is not None or prefs.max_duration is not None
    ):
        return "review", "duration_unknown"
    return None


def _archives(root):
    """Index checked source metadata; archive identity remains the raw content hash."""
    directory = archive.inside(root, "sources", "local")
    by_source, by_video = {}, defaultdict(set)
    if directory.is_dir():
        for folder in directory.iterdir():
            try:
                raw = archive.checked_bundle(
                    archive.inside(directory, folder.name), "metadata.json"
                )
                metadata = json.loads(raw["metadata.json"])
                sid = metadata["source_id"]
                if sid != f"local:{folder.name}":
                    continue
                by_source[sid] = metadata
                video = metadata.get("video") or {}
                if video.get("provider") == "youtube" and youtube.VIDEO_ID.fullmatch(
                    video.get("id", "")
                ):
                    by_video[video["id"]].add(sid)
            except (Failure, OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
    return by_source, by_video


def _save_state(db, url, vid, state, reason=None, source_id=None):
    with db:
        db.execute(
            "UPDATE collection_items SET state=?, reason=?, source_id=? WHERE subscription=? AND video_id=?",
            (state, reason, source_id, url, vid),
        )


def _set_stop(summary, code):
    summary["stop_reason"] = str(code)
    return summary


def collect(
    root,
    *,
    url=None,
    authorized=False,
    discovery_only=False,
    allowed_videos=None,
    limit=None,
    reuse_discovery=False,
    cancel=None,
    progress=None,
    confirm=None,
    expected_channels=None,
    now=None,
):
    """Scan one or all enabled subscriptions; process only the explicitly authorized scope.

    If supplied, confirm is called once with the plan, before any subtitle request.
    expected_channels pins the URLs shown in an operation-level authorization.
    Cancellation and stop conditions leave committed work and pending items intact.
    """
    if not authorized:
        raise Failure(
            "Confirm permission for the selected YouTube collection scope before scanning."
        )
    if limit is not None and not 1 <= limit <= 100:
        raise Failure("Collection limit must be between 1 and 100.")
    allowed = (
        None
        if allowed_videos is None
        else {youtube.video_id(vid) for vid in allowed_videos}
    )
    target = youtube.channel_url(url) if url else None
    now = now or datetime.now(UTC)
    try:
        with (
            exclusive_run(
                root,
                youtube.LABEL,
                ".acquisition.lock",
                "Another YouTube collection or acquisition is active.",
            ),
            weekly.workspace_state(root) as db,
        ):
            _migrate(db)
            rows = db.execute(
                "SELECT * FROM subscriptions WHERE (? IS NULL AND enabled=1) OR url=? ORDER BY url",
                (target, target),
            ).fetchall()
            if expected_channels is not None and {row["url"] for row in rows} != set(
                expected_channels
            ):
                raise Failure(
                    "The subscription scope changed. Go back and confirm the current channels."
                )
            if target and not rows:
                raise Failure("No subscription for that channel.")
            return _collect(
                root,
                db,
                rows,
                discovery_only,
                allowed,
                limit,
                reuse_discovery,
                target is not None,
                cancel,
                progress,
                confirm,
                now,
            )
    except RuntimeFailure as exc:
        raise Failure(str(exc)) from None


def _collect(
    root,
    db,
    subscriptions,
    discovery_only,
    allowed,
    limit,
    reuse_discovery,
    one_channel,
    cancel,
    progress,
    confirm,
    now,
):
    counts = dict.fromkeys(
        (
            "subscriptions",
            "discovered",
            "excluded",
            "already_acquired",
            "candidates",
            "checks_planned",
            "checked",
            "in_window",
            "unverified",
            "cached_scans",
            "targeted_scans",
            "recent_scans",
            "eligible",
            "completed",
            "unavailable",
            "failed",
            "review",
            "remaining",
            "incomplete_scans",
        ),
        0,
    )
    counts["subscriptions"] = len(subscriptions)
    counts["scan_errors"] = []
    counts["reasons"] = {}
    counts["stop_reason"] = None

    def report(stage):
        if progress:
            progress(
                stage,
                counts
                | {
                    "scan_errors": list(counts["scan_errors"]),
                    "reasons": dict(counts["reasons"]),
                },
            )

    if not subscriptions:
        return counts
    seen = set()
    settings = {
        sub["url"]: Preferences(**json.loads(sub["preferences"]))
        for sub in subscriptions
    }
    owners = {sub["url"]: sub["channel_id"] for sub in subscriptions}
    tooling = youtube.require_tooling()
    for sub in subscriptions:
        if cancel and cancel.is_set():
            _set_stop(counts, "cancelled")
            break
        url = sub["url"]
        if one_channel and allowed and not discovery_only and owners[url]:
            known = {
                row[0]
                for row in db.execute(
                    "SELECT video_id FROM collection_items WHERE subscription=?", (url,)
                )
            }
            if allowed <= known:
                # Explicit recovery of known videos requires no channel re-listing.
                counts["targeted_scans"] += 1
                continue
        if (
            reuse_discovery
            and not discovery_only
            and sub["last_scan_at"]
            and timedelta(0)
            <= now - datetime.fromisoformat(sub["last_scan_at"])
            < (
                timedelta(days=1)
                if db.execute(
                    "SELECT 1 FROM collection_items WHERE subscription=? AND state IN ('pending', 'failed', 'review') LIMIT 1",
                    (url,),
                ).fetchone()
                else SCAN_REUSE
            )
        ):
            counts["cached_scans"] += 1
            counts["incomplete_scans"] += not sub["last_scan_complete"]
            continue
        # A recent prefix is useful, but a truncated listing cannot prove the rest
        # of the ordering. Periodically verify wider coverage on a user-started scan.
        recent = bool(
            not discovery_only
            and sub["checkpoint"]
            and timedelta(0)
            <= _day(now) - date.fromisoformat(sub["checkpoint"])
            < OVERLAP
        )
        report("scanning")
        try:
            owners[url], entries, complete = _scan(
                db, sub, settings[url], tooling, now, cancel, recent=recent
            )
            seen.update(entry["id"] for entry in entries)
            counts["discovered"] = len(seen)
            counts["incomplete_scans"] += not complete
            counts["recent_scans"] += recent and not complete
        except youtube.AcquisitionError as exc:
            counts["incomplete_scans"] += 1
            counts["scan_errors"].append({"url": url, "code": str(exc.code)})
            if exc.code in (
                *youtube.STOP_CODES,
                youtube.Code.CANCELLED,
                youtube.Code.TOOL_OUTDATED,
                youtube.Code.TOOL_MISSING,
            ):
                _set_stop(counts, exc.code)
                break
    pending = {}
    excluded, archived, restricted, unavailable = {}, set(), set(), set()
    sources, video_sources = _archives(root)
    original_receipts = defaultdict(set)
    for link in db.execute(
        "SELECT video_id, source_id, reason FROM collection_items WHERE source_id IS NOT NULL"
    ):
        if link["source_id"] in sources:
            video_sources[link["video_id"]].add(link["source_id"])
            if link["reason"] == "original_verified":
                original_receipts[link["video_id"]].add(link["source_id"])
    reasons = Counter()
    in_window = set()
    unverified = set()
    unattempted = set()
    today = _day(now).isoformat()
    for row in db.execute(
        "SELECT * FROM collection_items ORDER BY (state != 'pending'), rowid"
    ):
        url, vid = row["subscription"], row["video_id"]
        if url not in settings:
            continue
        facts = json.loads(row["facts"])
        published = facts.get("published_on")
        if published and row["cutoff"] <= published <= today:
            in_window.add(vid)
        wanted = settings[url].language
        item = (vid, wanted.lower() if wanted else None)
        existing = next(
            (
                sid
                for sid in sorted(video_sources[vid])
                if (wanted is None and sid in original_receipts[vid])
                or youtube.archive_matches_language(sources[sid], wanted)
            ),
            None,
        )
        if existing:
            archived.add(item)
            if (allowed is None or vid in allowed) and (
                row["state"] != "acquired" or row["source_id"] != existing
            ):
                _save_state(
                    db,
                    url,
                    vid,
                    "acquired",
                    "original_verified" if existing in original_receipts[vid] else None,
                    existing,
                )
            continue
        if allowed is not None and vid not in allowed:
            restricted.add(item)
            continue
        if row["state"] == "acquired":
            _save_state(db, url, vid, "pending")
        decision = _decision(facts, settings[url], row["cutoff"])
        if decision:
            excluded[item] = decision[1]
            _save_state(db, url, vid, *decision)
        # Don't automatically retry known missing captions until preferences change.
        elif row["state"] == "unavailable":
            unavailable.add(item)
        elif owners[url] is not None:
            if row["state"] in ("pending", "acquired"):
                unattempted.add(item)
            if not published or published > today:
                unverified.add(item)
            pending.setdefault(item, []).append((url, row["cutoff"], facts))
    counts["already_acquired"] = len(archived)
    counts["unavailable"] = len(unavailable - pending.keys() - archived)
    excluded = {
        vid: reason
        for vid, reason in excluded.items()
        if vid not in pending and vid not in archived
    }
    counts["excluded"] = len(excluded)
    reasons.update(excluded.values())
    counts["outside_authorized_scope"] = len(restricted - archived)
    counts["candidates"] = len(pending)
    counts["remaining"] = len(pending)
    counts["in_window"] = len(in_window)
    counts["unverified"] = len(unverified)
    if not (counts["stop_reason"] or discovery_only):
        counts["checks_planned"] = min(limit, len(pending)) if limit else len(pending)
    # These are pending candidates: exact dates/durations may still rule them out.
    counts["reasons"] = dict(reasons)
    report("planning")
    if counts["stop_reason"] or discovery_only:
        return counts
    if pending and confirm and not confirm(counts | {"reasons": dict(reasons)}):
        return _set_stop(counts, "declined")

    def priority(entry):
        item, matches = entry
        recent = any(
            facts.get("published_on") and cutoff <= facts["published_on"] <= today
            for _, cutoff, facts in matches
        )
        approx = max(
            (facts.get("approx_timestamp") or 0 for _, _, facts in matches), default=0
        )
        return (item not in unattempted, -int(recent), -approx)

    work = sorted(pending.items(), key=priority)[:limit]
    for index, (item, matches) in enumerate(work):
        vid, _wanted = item
        if cancel and cancel.is_set():
            return _set_stop(counts, "cancelled")
        chosen = None

        def filter_video(info, matches=matches, vid=vid, item=item):
            nonlocal chosen
            first = None
            for url, cutoff, flat in matches:
                if info.get("channel_id") != owners[url]:
                    result = ("review", "channel_identity_unverified")
                else:
                    facts = flat | {
                        "published_on": youtube._published(info)
                        or flat.get("published_on"),
                        "duration": info.get("duration", flat.get("duration")),
                        "live_status": info.get("live_status")
                        or flat.get("live_status"),
                    }
                    published = facts.get("published_on")
                    if published and published <= today:
                        unverified.discard(item)
                        counts["unverified"] = len(unverified)
                        if published >= cutoff:
                            in_window.add(vid)
                            counts["in_window"] = len(in_window)
                    if published and published > today:
                        result = ("review", "publication_date_in_future")
                    else:
                        result = _decision(facts, settings[url], cutoff, final=True)
                    with db:
                        db.execute(
                            "UPDATE collection_items SET facts=? WHERE subscription=? AND video_id=?",
                            (json.dumps(facts), url, vid),
                        )
                if result is None:
                    chosen = url
                    counts["eligible"] += 1
                    return settings[url].language
                _save_state(db, url, vid, *result)
                if first is None or result[0] == "review":
                    first = result
            return first

        # When overlapping subscriptions have different preferences, choose the language
        # from the matching subscription before selecting a track, without fetching twice.
        if index % BATCH_SIZE == 0:
            counts["batch"] = index // BATCH_SIZE + 1
            if index:
                report("between_batches")
                if cancel is None:
                    sleep(BATCH_PAUSE)
                elif cancel.wait(BATCH_PAUSE):
                    return _set_stop(counts, "cancelled")
        report("collecting")
        try:
            result = youtube.collect_video(
                root, vid, tooling, cancel, now, filter_video
            )
        except youtube.AcquisitionError as exc:
            if exc.code == youtube.Code.CANCELLED:
                return _set_stop(counts, exc.code)
            counts["checked"] += 1
            state = "unavailable" if exc.code == youtube.Code.NO_SUBTITLES else "failed"
            _save_state(db, chosen or matches[0][0], vid, state, str(exc.code))
            counts[state] += 1
            reasons[str(exc.code)] += 1
            if state == "unavailable":
                counts["remaining"] -= 1
            counts["reasons"] = dict(reasons)
            if exc.code in (
                *youtube.STOP_CODES,
                youtube.Code.TOOL_OUTDATED,
                youtube.Code.TOOL_MISSING,
            ):
                return _set_stop(counts, exc.code)
        else:
            counts["checked"] += 1
            if isinstance(result, tuple):
                state, reason = result
                counts[state] += 1
                reasons[reason] += 1
                if state == "excluded":
                    counts["remaining"] -= 1
            else:
                for url, _, _ in matches:
                    _save_state(
                        db,
                        url,
                        vid,
                        "acquired",
                        "original_verified" if _wanted is None else None,
                        result["source_id"],
                    )
                counts[
                    "already_acquired"
                    if result.get("already_archived")
                    else "completed"
                ] += 1
                counts["remaining"] -= 1
            counts["reasons"] = dict(reasons)
    return counts
