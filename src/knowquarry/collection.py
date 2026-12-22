"""User-initiated channel discovery and subtitle collection. Never calls a model."""

import json
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from time import monotonic, sleep

from . import archive, weekly, youtube
from .archive import Failure
from .runtime import RuntimeFailure, exclusive_run

SCAN_LIMIT = 2000
BATCH_SIZE = 30
BATCH_PAUSE = 1
RECENT_SCAN_LIMIT = 100
INITIAL_CHECKS = 80
INITIAL_TOTAL = 120
ROUTINE_CHECKS = 12
ROUTINE_TOTAL = 24
HISTORY_TOTAL = 60
ROUTINE_SECONDS = 5 * 60
INITIAL_SECONDS = 25 * 60
HISTORY_SECONDS = 15 * 60
RECHECK_AFTER = timedelta(days=1)
LATE_CAPTIONS = timedelta(days=7)  # Captions can appear some time after an upload.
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


class Mode(StrEnum):
    SCAN = "scan"
    CONTINUE = "continue_recent"
    HISTORY = "verify_history"
    CATCH_UP = "catch_up"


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
                    """UPDATE collection_items SET
                       state=CASE WHEN state='acquired' THEN state ELSE 'pending' END,
                       reason=CASE WHEN state='acquired' THEN reason END,
                       facts=json_remove(facts, '$.recent_scope', '$.checked_at')
                       WHERE subscription=?""",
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


def _recent_cutoff(today, prefs):
    return (today - timedelta(days=prefs.lookback_days - 1)).isoformat()


def _potentially_recent(facts, stamp, cutoff, today):
    if published := facts.get("published_on"):
        return cutoff <= published <= today
    seen = facts.get("bounded_seen", "")
    if seen != stamp and seen[:10] < cutoff:
        return False
    hint = facts.get("approx_timestamp")
    # Give coarse hints some slack. Unknowns returned by the bounded listing
    # can be checked; unseen legacy undated entries stay available in History.
    hint_floor = datetime.fromisoformat(cutoff).replace(tzinfo=UTC) - OVERLAP
    return hint is None or hint >= hint_floor.timestamp()


def _scan(db, sub, prefs, tooling, now, stamp, cancel, *, recent, catch_up):
    """Store one listing. Only a recent scan may replace the saved recent scope."""
    channel = sub["channel_id"] or sub["url"]
    today = _day(now)
    cap = RECENT_SCAN_LIMIT if recent else SCAN_LIMIT
    owner, rows, complete = youtube.list_uploads(
        tooling,
        channel,
        cap,
        cancel,
        # Wider listings keep every entry: they can establish coverage, or look up
        # a requested video.
        skip_shorts=recent and prefs.exclude_shorts,
    )
    if sub["channel_id"] is not None and sub["channel_id"] != owner:
        raise youtube.AcquisitionError(
            youtube.Code.ACCESS_DENIED,
            "The channel identity changed. Collection stopped.",
        )
    anchor = _cutoff(sub, prefs, today)
    with db:
        for row in rows:
            patch = {key: value for key, value in row.items() if value is not None}
            if catch_up:
                patch["catch_up_seen"] = stamp
            if recent:
                patch["bounded_seen"] = stamp
                # Null explicitly clears a stale approximation, not an exact date.
                patch["approx_timestamp"] = row.get("approx_timestamp")
            db.execute(
                """INSERT INTO collection_items(subscription, video_id, facts, cutoff) VALUES (?, ?, ?, ?)
                   ON CONFLICT(subscription, video_id) DO UPDATE SET
                     facts=json_patch(collection_items.facts,
                       CASE WHEN json_extract(collection_items.facts, '$.live_status') = 'was_live'
                         THEN json_remove(excluded.facts, '$.live_status', '$.new_in_scan')
                         WHEN json_extract(collection_items.facts, '$.live_status') IN ('is_live', 'is_upcoming', 'post_live')
                           AND json_extract(excluded.facts, '$.live_status') IS NULL
                           AND COALESCE(json_extract(collection_items.facts, '$.checked_at'), '') < ?
                         THEN json_set(json_remove(excluded.facts, '$.new_in_scan'), '$.live_status', NULL)
                         ELSE json_remove(excluded.facts, '$.new_in_scan') END)""",
                (
                    sub["url"],
                    row["id"],
                    json.dumps({**patch, "new_in_scan": stamp}),
                    anchor,
                    (now - RECHECK_AFTER).isoformat(),
                ),
            )
        if recent:
            cutoff = _recent_cutoff(today, prefs)
            for vid, raw in db.execute(
                "SELECT video_id, facts FROM collection_items WHERE subscription=?",
                (sub["url"],),
            ):
                facts = json.loads(raw)
                if _potentially_recent(facts, stamp, cutoff, today.isoformat()):
                    db.execute(
                        """UPDATE collection_items SET facts=json_patch(facts, ?)
                           WHERE subscription=? AND video_id=?""",
                        (
                            json.dumps(
                                {
                                    "recent_scope": stamp,
                                    "recent_from": cutoff,
                                    "recent_through": today.isoformat(),
                                }
                            ),
                            sub["url"],
                            vid,
                        ),
                    )
        if recent or not (cancel and cancel.is_set()):
            covered = catch_up and complete
            db.execute(
                """UPDATE subscriptions SET channel_id=?, checkpoint=CASE WHEN ? THEN ? ELSE checkpoint END,
                   last_scan_at=CASE WHEN ? THEN ? ELSE last_scan_at END,
                   last_scan_complete=CASE WHEN ? THEN ? ELSE last_scan_complete END,
                   scan_from=? WHERE url=?""",
                (
                    owner,
                    covered,
                    today.isoformat(),
                    recent,
                    stamp,
                    recent,
                    complete,
                    None if covered else anchor,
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
    for folder in archive.entries(directory, archive.TRANSCRIPTS):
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
        except OSError as exc:  # It may be any video, so don't fetch that one again.
            raise archive.Unavailable(archive.TRANSCRIPTS) from exc
        except (Failure, ValueError, TypeError, KeyError, AttributeError):
            continue
    return by_source, by_video


def _cooling_down(facts, now):
    checked = facts.get("checked_at")
    return bool(checked) and now - datetime.fromisoformat(checked) < RECHECK_AFTER


def _captions_may_follow(facts, now):
    """A recent upload without captions is worth another look, at most once a day."""
    published = facts.get("published_on")
    return (
        published is not None
        and (_day(now) - LATE_CAPTIONS).isoformat() <= published
        and not _cooling_down(facts, now)
    )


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
    mode=Mode.SCAN,
    discovery_only=False,
    allowed_videos=None,
    limit=None,
    cancel=None,
    progress=None,
    confirm=None,
    expected_channels=None,
    expected_scopes=None,
    now=None,
):
    """Run one explicitly authorized operation; leave saved work intact on a stop."""
    if not authorized:
        raise Failure(
            "Confirm permission for the selected YouTube collection scope before scanning."
        )
    if limit is not None and not 1 <= limit <= 100:
        raise Failure("Collection limit must be between 1 and 100.")
    mode = Mode(mode)
    if mode != Mode.SCAN and (allowed_videos or discovery_only):
        raise Failure(
            "Use --video and --discovery-only with Scan & Collect, not continuation or history."
        )
    allowed = (
        None
        if allowed_videos is None
        else {youtube.video_id(vid) for vid in allowed_videos}
    )
    target = youtube.channel_url(url) if url else None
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
            if expected_scopes is not None:
                rows = [row for row in rows if row["url"] in expected_scopes]
                if (
                    mode != Mode.CONTINUE
                    or {row["url"]: row["last_scan_at"] for row in rows}
                    != expected_scopes
                ):
                    raise Failure(
                        "The recent discovery scope changed. Go back to Scan & Collect."
                    )
            if target and not rows:
                raise Failure("No subscription for that channel.")
            return _Operation(
                root,
                db,
                rows,
                mode,
                allowed,
                target is not None,
                (now or datetime.now(UTC)).astimezone(UTC),
                cancel,
                progress,
            ).run(limit, discovery_only, confirm)
    except RuntimeFailure as exc:
        raise Failure(str(exc)) from None


COLLECTION_STOPS = (
    *youtube.STOP_CODES,
    youtube.Code.CANCELLED,
    youtube.Code.TOOL_OUTDATED,
    youtube.Code.TOOL_MISSING,
)

# These describe the connection or the tool, not the video that happened to be active.
# Other stops can be specific to one video, so they keep its cooldown.
SHARED_STOPS = (
    youtube.Code.BOT_CHECK,
    youtube.Code.RATE_LIMITED,
    youtube.Code.TOOL_OUTDATED,
    youtube.Code.TOOL_MISSING,
)


@dataclass
class _Channel:
    prefs: Preferences
    owner: str | None
    scan: str | None
    initial: bool
    active: bool = False
    last_check: int = 0
    turns: int = 0


@dataclass
class _Candidate:
    url: str
    key: tuple[str, str | None]
    facts: dict
    cutoff: str
    anchor: str
    today: str
    retry: bool


class _Operation:
    def __init__(
        self, root, db, subs, mode, allowed, one_channel, now, cancel, progress
    ):
        self.root, self.db, self.subs = root, db, subs
        self.mode, self.allowed, self.one_channel = mode, allowed, one_channel
        self.now, self.cancel, self.progress = now, cancel, progress
        self.today = _day(now).isoformat()
        self.channels = {
            sub["url"]: _Channel(
                Preferences(**json.loads(sub["preferences"])),
                sub["channel_id"],
                sub["last_scan_at"],
                # Catch-up and targeted listings leave the first recent scan to do.
                not sub["last_scan_at"],
            )
            for sub in subs
        }
        # last_scan_at is also the identity of the persisted bounded scope. Ensure
        # a distinct value if two scans use the same clock reading.
        last_scan = max(
            (
                datetime.fromisoformat(ch.scan)
                for ch in self.channels.values()
                if ch.scan
            ),
            default=now - timedelta(microseconds=1),
        )
        self.stamp = max(now, last_scan + timedelta(microseconds=1)).isoformat()
        seconds = (
            HISTORY_SECONDS
            if mode in (Mode.HISTORY, Mode.CATCH_UP)
            else INITIAL_SECONDS
            if mode == Mode.CONTINUE or any(ch.initial for ch in self.channels.values())
            else HISTORY_SECONDS
            if allowed is not None
            else ROUTINE_SECONDS
        )
        self.deadline = monotonic() + seconds
        self.counts = dict.fromkeys(
            (
                "discovered",
                "excluded",
                "outside_window",
                "already_acquired",
                "candidates",
                "checks_planned",
                "checked",
                "subtitle_requests",
                "listing_requests",
                "listing_complete",
                "in_window",
                "unverified",
                "targeted_scans",
                "recent_scans",
                "eligible",
                "completed",
                "unavailable",
                "failed",
                "review",
                "needs_attention",
                "remaining",
                "incomplete_scans",
                "outside_authorized_scope",
                "requested_not_found",
                "recent_deferred",
                "historical_pending",
            ),
            0,
        )
        self.counts.update(
            subscriptions=len(subs), mode=str(mode), scan_errors=[], stop_reason=None
        )
        self.reasons = Counter()
        self.pending = defaultdict(list)
        self.queues = defaultdict(list)
        self.historical, self.archived, self.unverified, self.in_window = (
            set(),
            set(),
            set(),
            set(),
        )
        self.deferred = set()
        self.sequence = 0
        self.tooling = None

    def snapshot(self):
        recent = self.mode in (Mode.SCAN, Mode.CONTINUE) and self.allowed is None
        return self.counts | {
            "reasons": dict(self.reasons),
            "scan_errors": list(self.counts["scan_errors"]),
            "in_window": len(self.in_window),
            "unverified": len(self.unverified),
            "recent_deferred": len(self.deferred) if recent else 0,
            "historical_pending": len(self.historical - self.archived),
            "recent_scopes": {
                url: ch.scan
                for url, ch in self.channels.items()
                if ch.active and ch.scan
            }
            if recent
            else {},
        }

    def report(self, stage):
        if self.progress:
            self.progress(stage, self.snapshot())

    def stopped(self):
        if not self.counts["stop_reason"]:
            if self.cancel and self.cancel.is_set():
                self.counts["stop_reason"] = "cancelled"
            elif monotonic() >= self.deadline:
                self.counts["stop_reason"] = "time_budget"
        return self.counts["stop_reason"]

    def tooling_ready(self):
        if self.tooling is None:
            self.tooling = youtube.require_tooling()
        return self.tooling

    def discover(self):
        if self.mode in (Mode.CONTINUE, Mode.HISTORY):
            for ch in self.channels.values():
                ch.active = ch.owner is not None
            return
        counts = self.counts
        seen = set()
        catch_up = self.mode == Mode.CATCH_UP
        # Explicitly requested videos may be older than the recent listing.
        recent = not catch_up and self.allowed is None
        listed = {sub["url"]: sub["last_scan_at"] or "" for sub in self.subs}
        if catch_up:
            listed = dict.fromkeys(listed, "") | dict(
                self.db.execute(
                    """SELECT subscription, MAX(json_extract(facts, '$.catch_up_seen'))
                       FROM collection_items GROUP BY subscription
                       HAVING MAX(json_extract(facts, '$.catch_up_seen')) IS NOT NULL"""
                ).fetchall()
            )
        # Prefer channels that have gone longest without a listing when a prior
        # operation ran out of wall time before reaching everyone.
        for sub in sorted(self.subs, key=lambda row: listed[row["url"]]):
            if self.stopped():
                break
            url = sub["url"]
            ch = self.channels[url]
            if self.one_channel and self.allowed and ch.owner:
                known = {
                    row[0]
                    for row in self.db.execute(
                        "SELECT video_id FROM collection_items WHERE subscription=?",
                        (url,),
                    )
                }
                if self.allowed <= known:
                    ch.active = True
                    counts["targeted_scans"] += 1
                    continue
            tooling = self.tooling_ready()
            self.report("scanning")
            if self.stopped():
                break
            counts["listing_requests"] += 1
            try:
                ch.owner, entries, complete = _scan(
                    self.db,
                    sub,
                    ch.prefs,
                    tooling,
                    self.now,
                    self.stamp,
                    self.cancel,
                    recent=recent,
                    catch_up=catch_up,
                )
                ch.active = True
                if recent:
                    ch.scan = self.stamp
                seen.update(entry["id"] for entry in entries)
                counts["discovered"] = len(seen)
                counts["listing_complete"] += complete
                counts["incomplete_scans"] += not complete
                counts["recent_scans"] += recent
            except youtube.AcquisitionError as exc:
                counts["incomplete_scans"] += 1
                counts["scan_errors"].append({"url": url, "code": str(exc.code)})
                if exc.code in COLLECTION_STOPS:
                    counts["stop_reason"] = str(exc.code)
                    break

    def plan(self):
        counts = self.counts
        sources, video_sources = _archives(self.root)
        original_receipts = defaultdict(set)
        for link in self.db.execute(
            "SELECT video_id, source_id, reason FROM collection_items WHERE source_id IS NOT NULL"
        ):
            if link["source_id"] in sources:
                video_sources[link["video_id"]].add(link["source_id"])
                if link["reason"] == "original_verified":
                    original_receipts[link["video_id"]].add(link["source_id"])
        excluded, unavailable, restricted = {}, set(), set()
        scoped_archives = set()
        known = set()
        for row in self.db.execute("SELECT * FROM collection_items ORDER BY rowid"):
            url, vid = row["subscription"], row["video_id"]
            if url not in self.channels:
                continue
            known.add(vid)
            ch = self.channels[url]
            facts = json.loads(row["facts"])
            ch.last_check = max(ch.last_check, facts.get("checked_order", 0))
            ch.turns = max(ch.turns, facts.get("channel_turn", 0))
            wanted = ch.prefs.language
            key = vid, wanted.lower() if wanted else None
            existing = next(
                (
                    sid
                    for sid in sorted(video_sources[vid])
                    if (wanted is None and sid in original_receipts[vid])
                    or youtube.archive_matches_language(sources[sid], wanted)
                ),
                None,
            )
            latest = ch.scan is not None and facts.get("recent_scope") == ch.scan
            if self.mode == Mode.HISTORY:
                scope = ch.active and not latest
            elif self.mode == Mode.CATCH_UP:
                scope = ch.active
            elif self.allowed is not None:
                scope = ch.active and vid in self.allowed
                if not scope and not existing:
                    restricted.add(key)
            else:
                scope = ch.active and latest
            cutoff = (
                facts["recent_from"]
                if latest and self.allowed is None and self.mode != Mode.CATCH_UP
                else row["cutoff"]
            )
            today = (
                facts.get("recent_through", self.today)
                if self.mode == Mode.CONTINUE and latest
                else self.today
            )
            published = facts.get("published_on")
            if existing:
                self.archived.add(key)
                if scope:
                    scoped_archives.add(key)
                if scope and (
                    row["state"] != "acquired" or row["source_id"] != existing
                ):
                    _save_state(
                        self.db,
                        url,
                        vid,
                        "acquired",
                        "original_verified"
                        if existing in original_receipts[vid]
                        else None,
                        existing,
                    )
                if scope and published and self._in_window(url, published, today):
                    self.in_window.add(vid)
                continue
            if scope and published and self._in_window(url, published, today):
                self.in_window.add(vid)
            historical = not latest and self.allowed is None
            if not (scope or historical):
                continue
            decision = _decision(facts, ch.prefs, cutoff)
            if decision:
                # A verification may reveal an upload outside the recent window
                # but still eligible at its saved historical anchor.
                if scope:
                    excluded[key] = decision[1]
                if (
                    latest
                    and decision[1] == "outside_window"
                    and not _decision(facts, ch.prefs, row["cutoff"])
                ):
                    self.historical.add(key)
                continue
            late = row["state"] == "unavailable"
            if late and not (scope and _captions_may_follow(facts, self.now)):
                if scope:
                    unavailable.add(key)
                continue
            if historical:
                self.historical.add(key)
            if not scope:
                continue
            # Don't repeatedly extract already-reviewed ambiguous/failed entries.
            # A change in preferences invalidates the cooldown, not the exact date.
            interrupted = row["state"] == "failed" and row["reason"] in SHARED_STOPS
            if (
                row["state"] in ("failed", "review")
                and not interrupted
                and _cooling_down(facts, self.now)
            ):
                counts["needs_attention"] += 1
                continue
            if not published or published > today:
                self.unverified.add(key)
            self.pending[key].append(
                _Candidate(
                    url, key, facts, cutoff, row["cutoff"], today, interrupted or late
                )
            )
            self.queues[url].append(key)
        # Another matching subscription may have a durable receipt or be eligible
        # with different filters; don't double-count the same video/language.
        for key in self.archived:
            self.pending.pop(key, None)
            self.unverified.discard(key)
        counts["outside_authorized_scope"] = len(
            restricted - self.archived - self.pending.keys()
        )
        counts["requested_not_found"] = len((self.allowed or set()) - known)
        counts["already_acquired"] = len(scoped_archives)
        counts["unavailable"] = len(unavailable - self.archived - self.pending.keys())
        for key in excluded.keys() - self.pending.keys() - self.archived:
            reason = excluded[key]
            self.record_exclusion(reason)
        self.deferred.update(self.pending)
        if self.mode not in (Mode.HISTORY, Mode.CATCH_UP):
            # Recent items shared by another subscription are not optional backlog.
            # Catch-up and history leave the saved recent scope out of the backlog.
            self.historical.difference_update(self.pending)
        counts["remaining"] = counts["candidates"] = len(self.pending)
        self.sequence = max((ch.last_check for ch in self.channels.values()), default=0)

    def _in_window(self, url, published, today):
        # Display against a single current window per channel, not the saved
        # acquisition anchor of each individual record.
        return (
            _recent_cutoff(date.fromisoformat(today), self.channels[url].prefs)
            <= published
            <= today
        )

    def record_exclusion(self, reason):
        self.counts["excluded"] += 1
        self.counts["outside_window"] += reason == "outside_window"
        self.reasons[reason] += 1

    def schedule(self, limit):
        """Round robin over channels, alternating fresh and least-served candidates."""
        pools = {}
        for url, queued in self.queues.items():
            ch = self.channels[url]
            facts = {
                key: next(item.facts for item in self.pending[key] if item.url == url)
                for key in queued
                if key in self.pending
            }
            retries = {
                key for key in facts if any(item.retry for item in self.pending[key])
            }
            fifo = sorted(facts, key=lambda key: facts[key].get("checked_order", 0))
            priority = sorted(
                facts,
                key=lambda key: (
                    key in retries,
                    facts[key].get("new_in_scan") != ch.scan,
                    not facts[key].get("published_on")
                    and not facts[key].get("approx_timestamp"),
                    -(facts[key].get("approx_timestamp") or 0),
                    facts[key].get("checked_order", 0),
                ),
            )
            pools[url] = deque(fifo), deque(priority)
        channels = deque(
            sorted(pools, key=lambda url: (self.channels[url].last_check, url))
        )
        work, scheduled = [], set()
        assigned = Counter()
        routine = 0
        expanded = self.mode == Mode.CONTINUE or any(
            ch.initial for ch in self.channels.values()
        )
        total = (
            HISTORY_TOTAL
            if self.mode == Mode.HISTORY
            else INITIAL_TOTAL
            if expanded
            else ROUTINE_TOTAL
        )
        while channels and len(work) < min(limit or total, total):
            url = channels.popleft()
            ch = self.channels[url]
            if self.mode == Mode.HISTORY:
                cap, routine_channel = HISTORY_TOTAL, False
            else:
                routine_channel = self.mode != Mode.CONTINUE and not ch.initial
                cap = ROUTINE_CHECKS if routine_channel else INITIAL_CHECKS
            if assigned[url] >= cap or (routine_channel and routine >= ROUTINE_TOTAL):
                continue
            fifo, priority = pools[url]
            cadence = 4 if ch.initial else 2
            pool = (
                fifo
                if self.mode == Mode.HISTORY
                or (ch.turns + assigned[url]) % cadence == cadence - 1
                else priority
            )
            while pool and pool[0] in scheduled:
                pool.popleft()
            if pool:
                key = pool.popleft()
                scheduled.add(key)
                work.append((url, key))
                assigned[url] += 1
                routine += routine_channel
                channels.append(url)
        return work

    def check(self, url, key):
        vid, wanted = key
        matches = self.pending[key]
        # Prefer the subscription that reserved this turn when the same video and
        # language appear under several subscriptions.
        matches = sorted(matches, key=lambda item: item.url != url)
        eligible = []
        counts = self.counts

        def on_request(kind):
            counts[kind] += 1
            if kind == "checked":
                self.sequence += 1
                self.channels[url].turns += 1
                with self.db:
                    for item in matches:
                        item.facts.update(
                            checked_at=self.now.isoformat(), checked_order=self.sequence
                        )
                        if item.url == url:
                            item.facts["channel_turn"] = self.channels[url].turns
                        self.save_facts(item)

        def filter_video(info):
            first = None
            for item in matches:
                ch = self.channels[item.url]
                if info.get("channel_id") != ch.owner:
                    result = "review", "channel_identity_unverified"
                else:
                    item.facts.update(
                        published_on=youtube._published(info)
                        or item.facts.get("published_on"),
                        duration=info.get("duration", item.facts.get("duration")),
                        live_status=info.get("live_status")
                        or item.facts.get("live_status"),
                    )
                    published = item.facts.get("published_on")
                    if published and published <= item.today:
                        self.unverified.discard(key)
                        if self._in_window(item.url, published, item.today):
                            self.in_window.add(vid)
                    result = (
                        ("review", "publication_date_in_future")
                        if published and published > item.today
                        else _decision(item.facts, ch.prefs, item.cutoff, final=True)
                    )
                    with self.db:
                        self.save_facts(item)
                if result is None:
                    eligible.append(item.url)
                    continue
                _save_state(self.db, item.url, vid, *result)
                if result == ("excluded", "outside_window") and not _decision(
                    item.facts, ch.prefs, item.anchor
                ):
                    self.historical.add(key)
                    with self.db:
                        item.facts.pop("recent_scope", None)
                        self.save_facts(item)
                if first is None or result[0] == "review":
                    first = result
            if eligible:
                counts["eligible"] += 1
                return self.channels[eligible[0]].prefs.language
            return first

        try:
            result = youtube.collect_video(
                self.root,
                vid,
                self.tooling,
                self.cancel,
                self.now,
                filter_video,
                on_request=on_request,
            )
        except youtube.AcquisitionError as exc:
            owners = eligible or [item.url for item in matches]
            if exc.code == youtube.Code.CANCELLED:
                # An unfinished check is not a result, so it starts no cooldown.
                for owner in owners:
                    _save_state(self.db, owner, vid, "pending")
            else:
                state = (
                    "unavailable" if exc.code == youtube.Code.NO_SUBTITLES else "failed"
                )
                for owner in owners:
                    _save_state(self.db, owner, vid, state, str(exc.code))
                counts[state] += 1
                self.reasons[str(exc.code)] += 1
                if exc.code not in SHARED_STOPS:
                    self.deferred.discard(key)
                if state == "unavailable":
                    counts["remaining"] -= 1
                    self.historical.discard(key)
            if exc.code in COLLECTION_STOPS:
                counts["stop_reason"] = str(exc.code)
        else:
            self.deferred.discard(key)
            if isinstance(result, tuple):
                state, reason = result
                if state == "excluded":
                    self.record_exclusion(reason)
                    counts["remaining"] -= 1
                    if reason != "outside_window" or not any(
                        not _decision(
                            item.facts, self.channels[item.url].prefs, item.anchor
                        )
                        for item in matches
                    ):
                        self.historical.discard(key)
                else:
                    counts[state] += 1
                    self.reasons[reason] += 1
            else:
                for owner in eligible:
                    _save_state(
                        self.db,
                        owner,
                        vid,
                        "acquired",
                        "original_verified" if wanted is None else None,
                        result["source_id"],
                    )
                counts[
                    "already_acquired"
                    if result.get("already_archived")
                    else "completed"
                ] += 1
                counts["remaining"] -= 1
                self.historical.discard(key)

    def save_facts(self, item):
        self.db.execute(
            "UPDATE collection_items SET facts=? WHERE subscription=? AND video_id=?",
            (json.dumps(item.facts), item.url, item.key[0]),
        )

    def run(self, limit, discovery_only, confirm):
        if not self.channels:
            return self.snapshot()
        self.discover()
        self.plan()
        listing_only = discovery_only or self.mode == Mode.CATCH_UP
        work = self.schedule(limit) if not (listing_only or self.stopped()) else []
        self.counts["checks_planned"] = len(work)
        self.report("planning")
        if listing_only or self.stopped():
            return self.snapshot()
        if work and confirm and not confirm(self.snapshot()):
            return _set_stop(self.snapshot(), "declined")
        for index, (url, key) in enumerate(work):
            if self.stopped():
                break
            if index % BATCH_SIZE == 0:
                self.counts["batch"] = index // BATCH_SIZE + 1
                if index:
                    self.report("between_batches")
                    if self.cancel is None:
                        sleep(BATCH_PAUSE)
                    else:
                        self.cancel.wait(BATCH_PAUSE)
            self.report("collecting")
            if self.stopped():
                break
            self.tooling_ready()
            if self.stopped():
                break
            self.check(url, key)
        if not self.counts["stop_reason"] and self.deferred:
            self.counts["stop_reason"] = "work_budget"
        return self.snapshot()
