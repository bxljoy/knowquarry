"""Synthetic channel histories; count yt-dlp launches without a network or real sleeps."""

import json
import threading
from collections import Counter
from datetime import timedelta
from pathlib import Path

import legacy
import pytest
from test_youtube import CHANNEL, MANUAL, OWNER, OWNER_URL, TODAY, flat, full, workspace

from knowquarry import archive, collection, weekly, youtube


class Provider:
    """Fake the subprocess result, not the planning, filtering, or archive paths."""

    def __init__(self, monkeypatch):
        self.listings = {}
        self.metadata = {}
        self.errors = {}
        self.requests = []
        self.clock = 0
        self.after_request = lambda *_: None
        monkeypatch.setattr(
            youtube,
            "require_tooling",
            lambda: youtube.Tooling(executable="fake-yt-dlp"),
        )
        monkeypatch.setattr(youtube, "run_process", self.run)
        monkeypatch.setattr(collection, "BATCH_PAUSE", 0)
        if hasattr(collection, "monotonic"):
            monkeypatch.setattr(collection, "monotonic", lambda: self.clock)

    def listing(self, entries, channel=CHANNEL, owner=OWNER, **fields):
        self.listings[channel] = self.listings[youtube.channel_url(owner)] = {
            "id": owner,
            "entries": entries,
            **fields,
        }

    def request_ids(self, kind):
        return [value for request, value in self.requests if request == kind]

    def run(self, _label, argv, stdin, timeout, env, work, _unused, record, **kwargs):
        assert "--skip-download" in argv and "--no-cookies" in argv
        assert argv[argv.index("--fragment-retries") + 1] == "0"
        assert "--sleep-requests" in argv and "--no-remote-components" in argv
        if "--flat-playlist" in argv:
            kind, value = "listing", argv[-1]
            listing = self.listings[value]
            cap = int(argv[argv.index("--playlist-end") + 1])

            def slice_tabs(node):
                return node | {
                    "entries": [
                        slice_tabs(entry) if "entries" in entry else entry
                        for entry in node["entries"][:cap]
                    ]
                }

            output = json.dumps(slice_tabs(listing)).encode()
        elif "--load-info-json" in argv:
            kind = "subtitle"
            info = json.loads(
                Path(argv[argv.index("--load-info-json") + 1]).read_text()
            )
            value = info["id"]
            (work / "subtitle.en.vtt").write_text(MANUAL.rstrip() + " " + value + "\n")
            output = b""
        else:
            assert "--dump-single-json" in argv
            kind, value = "metadata", argv[-1].split("v=")[-1]
            output = json.dumps(self.metadata[value]).encode()
        self.requests.append((kind, value))
        self.after_request(kind, value)
        error = self.errors.get((kind, value))
        record.exit_code, record.stderr = (1, error.encode()) if error else (0, b"")
        return output


@pytest.fixture
def provider(monkeypatch):
    return Provider(monkeypatch)


def ids(count, prefix="video", start=0):
    return [f"{prefix}{i:0{11 - len(prefix)}d}" for i in range(start, start + count)]


def scan(root, **kwargs):
    return collection.collect(
        root, authorized=True, now=kwargs.pop("now", TODAY), **kwargs
    )


def assert_requests(provider, result, *, listing, metadata, subtitle):
    assert tuple(
        len(provider.request_ids(kind)) for kind in ("listing", "metadata", "subtitle")
    ) == (
        listing,
        metadata,
        subtitle,
    )
    assert (
        result["listing_requests"],
        result["checked"],
        result["subtitle_requests"],
    ) == (
        listing,
        metadata,
        subtitle,
    )


def legacy_backlog(root, provider):
    """Persist v0.2.0 schema-3 facts and real synthetic source receipts."""
    vids = ids(1624)
    archived, excluded, pending = vids[:59], vids[59:447], vids[447:]
    new = ids(5, start=len(vids))
    collection.subscribe(root, CHANNEL, collection.Preferences())
    stored = {}
    for vid in archived:
        stored[vid] = archive.store(
            root,
            (MANUAL.rstrip() + " " + vid + "\n").encode(),
            {
                "format": ".vtt",
                "normalizer": archive.YOUTUBE_VTT,
                "title": vid,
                "language": "en",
                "caption_type": "manual",
                "video": {
                    "provider": "youtube",
                    "id": vid,
                    "channel_id": OWNER,
                    "published_on": "2026-12-12",
                    "date_provenance": "exact",
                },
            },
        )["source_id"]
    with weekly.workspace_state(root) as db, db:
        db.execute(
            """UPDATE subscriptions SET channel_id=?, checkpoint='2026-12-01',
               scan_from='2026-11-29', last_scan_complete=0, last_scan_at='2026-12-16T18:00:00+00:00'""",
            (OWNER,),
        )
        for group, state, reason, date in (
            (archived, "acquired", None, "2026-12-12"),
            (excluded, "excluded", "outside_window", "2025-01-01"),
            (pending, "pending", None, None),
        ):
            db.executemany(
                """INSERT INTO collection_items(subscription, video_id, facts, cutoff, state, reason, source_id)
                   VALUES (?, ?, ?, '2026-11-29', ?, ?, ?)""",
                [
                    (
                        CHANNEL,
                        vid,
                        json.dumps(
                            {"kind": "video", "published_on": date}
                            if date
                            else {"kind": "video"}
                        ),
                        state,
                        reason,
                        stored.get(vid),
                    )
                    for vid in group
                ],
            )
    # Nonchronological and mixed with unresolved old hints within the bounded prefix.
    older = [flat(vid, timestamp=1) for vid in pending]
    provider.listing(
        older[:10]
        + [flat(vid) for vid in new[:2] + archived]
        + [flat(vid, timestamp=1) for vid in excluded[:5]]
        + [flat(vid, timestamp=int(TODAY.timestamp())) for vid in new[2:]]
        + older[10:]
        + [flat(vid) for vid in excluded[5:]],
    )
    provider.metadata = {vid: full(vid, upload_date="20250101") for vid in pending}
    provider.metadata.update({vid: full(vid, upload_date="20261217") for vid in new})
    return archived, excluded, pending, new


def test_legacy_backlog_does_not_block_fresh_discovery(tmp_path, provider):
    root = workspace(tmp_path)
    archived, excluded, pending, new = legacy_backlog(root, provider)
    [before] = collection.subscriptions(root)
    result = scan(root)
    assert_requests(provider, result, listing=1, metadata=5, subtitle=5)
    assert set(provider.request_ids("metadata")) == set(new)
    assert result["discovered"] == 100
    assert result["recent_deferred"] == 0 and result["historical_pending"] == 1177
    assert result["completed"] == 5 and result["already_acquired"] == 59
    assert result["in_window"] == 64 and result["unverified"] == 0
    assert result["stop_reason"] is None and result["listing_complete"] == 0
    [after] = collection.subscriptions(root)
    assert {key: after[key] for key in ("checkpoint", "scan_from", "preferences")} == {
        key: before[key] for key in ("checkpoint", "scan_from", "preferences")
    }
    with weekly.workspace_state(root) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert dict(
            db.execute("SELECT state, COUNT(*) FROM collection_items GROUP BY state")
        ) == {
            "acquired": len(archived) + len(new),
            "excluded": len(excluded),
            "pending": len(pending),
        }
        assert (
            db.execute(
                "SELECT COUNT(*) FROM collection_items WHERE cutoff != '2026-11-29'"
            ).fetchone()[0]
            == 0
        )
    provider.requests.clear()
    second = scan(root)
    assert_requests(provider, second, listing=1, metadata=0, subtitle=0)
    assert second["already_acquired"] == 64 and second["historical_pending"] == len(
        pending
    )
    assert not (root / "analyses").exists() and legacy.jobs(root) == []


@pytest.mark.parametrize("count", [60, 100])
def test_initial_pass_and_recent_continuation_across_batches(tmp_path, provider, count):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    vids = ids(count)
    provider.listing([flat(vid) for vid in vids])
    provider.metadata = {vid: full(vid) for vid in vids}
    paced, approvals = [], []

    def progress(stage, counts):
        if stage == "between_batches":
            paced.append(counts["checked"])

    initial = scan(
        root,
        progress=progress,
        confirm=lambda counts: approvals.append(counts["checks_planned"]) or True,
    )
    checked = min(count, 80)
    assert_requests(provider, initial, listing=1, metadata=checked, subtitle=checked)
    assert approvals == [checked] and paced == list(range(30, checked, 30))
    assert (
        initial["recent_deferred"] == count - checked
        and initial["historical_pending"] == 0
    )
    assert initial["stop_reason"] == ("work_budget" if count > checked else None)
    if count > checked:
        provider.requests.clear()
        continued = scan(
            root,
            mode=collection.Mode.CONTINUE,
            expected_scopes=initial["recent_scopes"],
        )
        assert_requests(provider, continued, listing=0, metadata=20, subtitle=20)
        assert continued["recent_deferred"] == 0 and continued["already_acquired"] == 80
    assert collection.subscriptions(root)[0]["checkpoint"] is None


def test_routine_reserves_turns_for_saved_recent_work(tmp_path, provider):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    carried = ids(24)
    provider.listing([flat(vid) for vid in carried])
    provider.metadata = {vid: full(vid) for vid in carried}
    scan(root, discovery_only=True)
    for number in range(4):
        provider.requests.clear()
        new = ids(12, "new", start=12 * number)
        provider.metadata.update({vid: full(vid) for vid in new})
        provider.listing([flat(vid, timestamp=int(TODAY.timestamp())) for vid in new])
        current = scan(root)
        assert_requests(provider, current, listing=1, metadata=12, subtitle=12)
        checked = provider.request_ids("metadata")
        assert len(set(carried) & set(checked)) == 6
        assert len(set(new) & set(checked)) == 6
        carried = [vid for vid in carried if vid not in checked]
    assert carried == []


def channel_pool(root, provider, channels=3, count=24, **listing):
    groups = []
    for i in range(channels):
        owner, url = f"UC{i:022}", f"https://www.youtube.com/@channel-{i}"
        collection.subscribe(root, url, collection.Preferences())
        vids = ids(count, f"c{i:02}")
        groups.append(vids)
        provider.listing(
            [flat(vid, channel_id=owner) for vid in vids], channel=url, owner=owner
        )
        provider.metadata.update({vid: full(vid, channel_id=owner) for vid in vids})
    scan(root, **(listing or {"discovery_only": True}))
    provider.requests.clear()
    return groups


def test_routine_shared_budget_is_round_robin(tmp_path, provider):
    root = workspace(tmp_path)
    groups = channel_pool(root, provider)
    result = scan(root)
    assert_requests(provider, result, listing=3, metadata=24, subtitle=24)
    assert Counter(vid[:3] for vid in provider.request_ids("metadata")) == {
        f"c{i:02}": 8 for i in range(3)
    }
    assert provider.request_ids("metadata")[:3] == [group[0] for group in groups]
    assert result["recent_deferred"] == 48


def test_fairness_rotates_when_one_pass_cannot_check_all_channels(
    tmp_path, provider, monkeypatch
):
    root = workspace(tmp_path)
    groups = channel_pool(root, provider, count=4)
    monkeypatch.setattr(collection, "ROUTINE_TOTAL", 2)
    first = scan(root)
    assert_requests(provider, first, listing=3, metadata=2, subtitle=2)
    assert provider.request_ids("metadata") == [groups[0][0], groups[1][0]]
    provider.requests.clear()
    second = scan(root)
    assert_requests(provider, second, listing=3, metadata=2, subtitle=2)
    assert provider.request_ids("metadata")[0] == groups[2][0]


@pytest.mark.parametrize(
    "exclude_shorts, shorts_listed, videos_listed", [(True, 0, 98), (False, 49, 49)]
)
def test_balanced_tab_listing_gives_no_slots_to_excluded_shorts(
    tmp_path, provider, exclude_shorts, shorts_listed, videos_listed
):
    root = workspace(tmp_path)
    [stream, active] = ids(2, "stream")
    videos, shorts = ids(101), ids(101, "short")
    collection.subscribe(
        root, CHANNEL, collection.Preferences(exclude_shorts=exclude_shorts)
    )
    provider.listing(
        [
            {"entries": [flat(vid, timestamp=1) for vid in videos]},
            {
                "entries": [
                    flat(
                        vid,
                        url=f"https://www.youtube.com/shorts/{vid}",
                        duration=45,
                        timestamp=1,
                    )
                    for vid in shorts
                ]
            },
            {
                "entries": [
                    flat(active, live_status="is_live"),
                    flat(stream, live_status="was_live", duration=45),
                ]
            },
        ]
    )
    provider.metadata[stream] = full(stream, live_status="was_live", duration=45)
    result = scan(root)
    assert_requests(provider, result, listing=1, metadata=1, subtitle=1)
    assert result["discovered"] == 100 and result["listing_complete"] == 0
    with weekly.workspace_state(root) as db:
        saved = {row[0] for row in db.execute("SELECT video_id FROM collection_items")}
    assert len(saved & set(shorts)) == shorts_listed
    assert len(saved & set(videos)) == videos_listed
    assert result["reasons"]["live_or_upcoming"] == 1
    assert provider.request_ids("metadata") == [stream]
    assert result["historical_pending"] == shorts_listed + videos_listed


def test_short_also_listed_as_a_video_takes_no_recent_slot(tmp_path, provider):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    [short] = ids(1, "short")
    videos = ids(100)
    provider.listing(
        [
            {"entries": [flat(vid) for vid in [short, *videos[:99]]]},
            {
                "entries": [
                    flat(short, url=f"https://www.youtube.com/shorts/{short}"),
                    flat(videos[99]),
                ]
            },
        ]
    )
    result = scan(root, discovery_only=True)
    assert result["discovered"] == result["recent_deferred"] == 100
    # A catch-up listing can establish coverage, so it still records the Short.
    deep = scan(root, mode=collection.Mode.CATCH_UP, now=TODAY + timedelta(minutes=5))
    assert deep["listing_complete"] == 1 and deep["reasons"]["short"] == 1


def test_soft_deadline_finishes_active_video_but_starts_no_more(tmp_path, provider):
    root = workspace(tmp_path)
    groups = channel_pool(root, provider, channels=1, count=3)
    provider.after_request = lambda kind, _: (
        setattr(provider, "clock", collection.ROUTINE_SECONDS + 1)
        if kind == "metadata"
        else None
    )
    result = scan(root)
    assert_requests(provider, result, listing=1, metadata=1, subtitle=1)
    assert result["stop_reason"] == "time_budget" and result["recent_deferred"] == 2
    assert provider.request_ids("subtitle") == [groups[0][0]]
    provider.requests.clear()
    provider.after_request = lambda *_: None
    continued = scan(
        root, mode=collection.Mode.CONTINUE, expected_scopes=result["recent_scopes"]
    )
    assert_requests(provider, continued, listing=0, metadata=2, subtitle=2)


def test_soft_deadline_during_listing_does_not_start_another_channel(
    tmp_path, provider
):
    root = workspace(tmp_path)
    channel_pool(root, provider, channels=2, count=2)
    provider.after_request = lambda kind, _: (
        setattr(provider, "clock", collection.ROUTINE_SECONDS + 1)
        if kind == "listing"
        else None
    )
    result = scan(root)
    assert_requests(provider, result, listing=1, metadata=0, subtitle=0)
    assert result["stop_reason"] == "time_budget" and result["recent_deferred"] == 2
    assert len(result["recent_scopes"]) == 1
    provider.requests.clear()
    provider.after_request = lambda *_: None
    continued = scan(
        root, mode=collection.Mode.CONTINUE, expected_scopes=result["recent_scopes"]
    )
    assert_requests(provider, continued, listing=0, metadata=2, subtitle=2)


@pytest.mark.parametrize("mode", [collection.Mode.SCAN, collection.Mode.HISTORY])
@pytest.mark.parametrize("kind", ["metadata", "subtitle"])
def test_provider_block_stops_remaining_channels_and_batches(
    tmp_path, provider, mode, kind
):
    root = workspace(tmp_path)
    # An explicit listing-only catch-up saves candidates for history verification.
    listing = (
        {"mode": collection.Mode.CATCH_UP} if mode == collection.Mode.HISTORY else {}
    )
    groups = channel_pool(root, provider, channels=2, count=3, **listing)
    provider.errors[(kind, groups[0][0])] = "ERROR: HTTP Error 429: Too Many Requests"
    result = scan(root, mode=mode)
    assert_requests(
        provider,
        result,
        listing=2 if mode == collection.Mode.SCAN else 0,
        metadata=1,
        subtitle=int(kind == "subtitle"),
    )
    assert result["stop_reason"] == "rate_limited" and result["completed"] == 0
    assert result["failed"] == 1
    assert provider.request_ids("metadata") == [groups[0][0]]


def test_known_exclusions_and_missing_captions_are_reused_without_requests(
    tmp_path, provider
):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    old, no_captions, uncertain = ids(3)
    # A flat date is not a substitute for the full-extraction date.
    provider.listing(
        [flat(old), flat(no_captions), flat(uncertain, upload_date="20261217")]
    )
    provider.metadata = {
        old: full(old, upload_date="20210201"),
        no_captions: full(no_captions, subtitles={}, automatic_captions={}),
        uncertain: full(uncertain, upload_date=None),
    }
    first = scan(root)
    assert_requests(provider, first, listing=1, metadata=3, subtitle=0)
    assert (
        first["excluded"]
        == first["outside_window"]
        == first["unavailable"]
        == first["review"]
        == 1
    )
    assert first["in_window"] == 1 and first["historical_pending"] == 0
    provider.requests.clear()
    provider.listing(
        [
            flat(vid, timestamp=int(TODAY.timestamp()))
            for vid in (old, no_captions, uncertain)
        ]
    )
    second = scan(root)
    assert_requests(provider, second, listing=1, metadata=0, subtitle=0)
    assert (
        second["unavailable"] == second["needs_attention"] == second["in_window"] == 1
    )


def test_an_incomplete_catch_up_does_not_change_checkpoint_or_drop_records(
    tmp_path, provider
):
    root = workspace(tmp_path)
    collection.subscribe(root, CHANNEL, collection.Preferences())
    provider.listing([])
    scan(root, mode=collection.Mode.CATCH_UP)
    [before] = collection.subscriptions(root)
    a, b = ids(2)
    provider.listing(
        [{"entries": [flat(a)], "playlist_count": 100}, {"entries": [flat(b)]}]
    )
    result = scan(root, mode=collection.Mode.CATCH_UP, now=TODAY + timedelta(days=1))
    assert result["incomplete_scans"] == 1 and result["discovered"] == 2
    assert result["historical_pending"] == 2
    assert collection.subscriptions(root)[0]["checkpoint"] == before["checkpoint"]
    with weekly.workspace_state(root) as db:
        assert {
            row[0] for row in db.execute("SELECT video_id FROM collection_items")
        } == {a, b}
    assert provider.request_ids("listing") == [CHANNEL, OWNER_URL]


def single_channel(root, provider, count):
    collection.subscribe(root, CHANNEL, collection.Preferences())
    vids = ids(count)
    provider.listing([flat(vid) for vid in vids])
    provider.metadata = {vid: full(vid) for vid in vids}
    return vids


@pytest.mark.parametrize("url", [CHANNEL, None])
def test_requested_video_beyond_the_recent_listing_is_collected(
    tmp_path, provider, url
):
    root = workspace(tmp_path)
    vids = single_channel(root, provider, 150)
    missing = "notlisted00"
    result = scan(root, url=url, allowed_videos=[vids[129], missing])
    assert_requests(provider, result, listing=1, metadata=1, subtitle=1)
    assert provider.request_ids("metadata") == [vids[129]]
    assert result["completed"] == 1 and result["requested_not_found"] == 1
    # A targeted listing establishes neither coverage nor a recent scope.
    [sub] = collection.subscriptions(root)
    assert sub["checkpoint"] is None and sub["last_scan_at"] is None


def test_targeted_listing_keeps_the_saved_recent_scope(tmp_path, provider):
    root = workspace(tmp_path)
    vids = single_channel(root, provider, 150)
    first = scan(root)
    assert first["recent_deferred"] == 20
    scan(root, allowed_videos=[vids[129]], now=TODAY + timedelta(minutes=5))
    provider.requests.clear()
    continued = scan(
        root, mode=collection.Mode.CONTINUE, expected_scopes=first["recent_scopes"]
    )
    assert_requests(provider, continued, listing=0, metadata=20, subtitle=20)


@pytest.mark.parametrize("kind", ["metadata", "subtitle"])
@pytest.mark.parametrize(
    "error, code, retried",
    [
        ("ERROR: HTTP Error 429: Too Many Requests", "rate_limited", True),
        ("ERROR: HTTP Error 403: Forbidden", "access_denied", False),
    ],
)
def test_only_shared_stops_skip_the_video_cooldown(
    tmp_path, provider, kind, error, code, retried
):
    root = workspace(tmp_path)
    vids = single_channel(root, provider, 3)
    provider.errors[(kind, vids[0])] = error
    stopped = scan(root)
    assert stopped["stop_reason"] == code and stopped["failed"] == 1
    assert stopped["recent_deferred"] == 2 + retried
    provider.errors.clear()
    provider.requests.clear()
    again = scan(root, now=TODAY + timedelta(hours=1))
    # The interrupted video goes last, so it cannot keep blocking the others.
    assert provider.request_ids("metadata") == vids[1:] + vids[:1] * retried
    assert again["completed"] == 2 + retried
    assert again["needs_attention"] == 1 - retried


def test_catch_up_keeps_the_saved_recent_scope(tmp_path, provider):
    root = workspace(tmp_path)
    single_channel(root, provider, 150)
    first = scan(root)
    caught_up = scan(
        root, mode=collection.Mode.CATCH_UP, now=TODAY + timedelta(minutes=5)
    )
    assert caught_up["listing_complete"] == 1
    assert caught_up["historical_pending"] == 50
    assert collection.subscriptions(root)[0]["checkpoint"] == "2026-12-17"
    provider.requests.clear()
    continued = scan(
        root, mode=collection.Mode.CONTINUE, expected_scopes=first["recent_scopes"]
    )
    assert_requests(provider, continued, listing=0, metadata=20, subtitle=20)


def test_catch_up_does_not_use_up_the_initial_budget(tmp_path, provider):
    root = workspace(tmp_path)
    single_channel(root, provider, 60)
    scan(root, mode=collection.Mode.CATCH_UP)
    provider.requests.clear()
    result = scan(root, now=TODAY + timedelta(minutes=5))
    assert_requests(provider, result, listing=1, metadata=60, subtitle=60)


def test_interrupted_catch_up_rotates_to_unlisted_channels(tmp_path, provider):
    root = workspace(tmp_path)
    channel_pool(root, provider, channels=2, count=2)
    provider.after_request = lambda *_: setattr(
        provider, "clock", provider.clock + collection.HISTORY_SECONDS + 1
    )
    for minutes in (1, 2):
        scan(
            root,
            mode=collection.Mode.CATCH_UP,
            now=TODAY + timedelta(minutes=minutes),
        )
    assert len(set(provider.request_ids("listing"))) == 2


def without_captions(vid, **fields):
    return full(vid, subtitles={}, automatic_captions={}, **fields)


def test_late_captions_are_collected_after_a_daily_recheck(tmp_path, provider):
    root = workspace(tmp_path)
    [vid] = single_channel(root, provider, 1)
    provider.metadata[vid] = without_captions(vid, upload_date="20261217")
    assert scan(root)["unavailable"] == 1
    # Still missing a day later: that check starts a new cooldown.
    for hours, checks in ((23, 0), (25, 1), (48, 0)):
        provider.requests.clear()
        result = scan(root, now=TODAY + timedelta(hours=hours))
        assert_requests(provider, result, listing=1, metadata=checks, subtitle=0)
        assert result["unavailable"] == 1 and result["recent_deferred"] == 0
    provider.metadata[vid] = full(vid, upload_date="20261217")
    provider.requests.clear()
    result = scan(root, now=TODAY + timedelta(hours=50))
    assert_requests(provider, result, listing=1, metadata=1, subtitle=1)
    assert result["completed"] == 1 and result["unavailable"] == 0


@pytest.mark.parametrize("days, checks", [(7, 1), (8, 0)])
def test_missing_captions_are_final_a_week_after_publication(
    tmp_path, provider, days, checks
):
    root = workspace(tmp_path)
    [vid] = single_channel(root, provider, 1)
    provider.metadata[vid] = without_captions(vid, upload_date="20261217")
    scan(root)
    provider.requests.clear()
    result = scan(root, now=TODAY + timedelta(days=days))
    assert_requests(provider, result, listing=1, metadata=checks, subtitle=0)
    assert result["unavailable"] == 1


def test_v020_missing_captions_are_rechecked_after_new_uploads(tmp_path, provider):
    root = workspace(tmp_path)
    [late] = single_channel(root, provider, 1)
    provider.metadata[late] = without_captions(late, upload_date="20261217")
    scan(root)
    with weekly.workspace_state(root) as db, db:
        # v0.2.0 recorded the publication date but not when it was checked.
        db.execute(
            "UPDATE collection_items SET facts=json_remove(facts, '$.checked_at')"
        )
    [new] = ids(1, "new")
    provider.metadata |= {late: full(late), new: full(new)}
    provider.listing([flat(late), flat(new)])
    provider.requests.clear()
    result = scan(root, now=TODAY + timedelta(minutes=5))
    assert provider.request_ids("metadata") == [new, late]
    assert result["completed"] == 2


def test_canceled_recheck_starts_no_cooldown(tmp_path, provider):
    root = workspace(tmp_path)
    [vid] = single_channel(root, provider, 1)
    provider.metadata[vid] = without_captions(vid, upload_date="20261217")
    scan(root)
    provider.metadata[vid] = full(vid, upload_date="20261217")
    cancel = threading.Event()
    provider.after_request = lambda kind, _: kind == "metadata" and cancel.set()
    later = TODAY + timedelta(days=1)
    canceled = scan(root, now=later, cancel=cancel)
    assert canceled["stop_reason"] == "cancelled" and canceled["completed"] == 0
    provider.after_request = lambda *_: None
    assert scan(root, now=later + timedelta(minutes=5))["completed"] == 1
