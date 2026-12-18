"""Presentation tests with synthetic rolling captions; no regenerated archive data."""

import json
from pathlib import Path

import pytest

from knowquarry import archive, transcript_view

ROLLING = b"""WEBVTT

00:00:04.500 --> 00:00:06.620 align:start position:0%
Start with<00:00:05.200><c> the error.</c>

00:00:06.620 --> 00:00:06.700 align:start position:0%
Start with the error.

00:00:06.700 --> 00:00:09.250 align:start position:0%
Start with the error.
Record<00:00:07.300><c> the output.</c>

00:00:11.500 --> 00:00:13.600 align:start position:0%
Record the output.
Compare the working example &amp; the failing one.

00:00:13.600 --> 00:00:14.900 align:start position:0%
Compare the working example &amp; the failing one.
Keep both examples.
"""


def test_rolling_caption_views_preserve_words_times_and_segment_mapping(tmp_path):
    root = tmp_path.resolve()
    saved = archive.store(
        root,
        ROLLING,
        {
            "format": ".vtt",
            "normalizer": archive.YOUTUBE_ASR_VTT,
            "title": "Workshop",
            "language": "en-GB",
            "caption_type": "auto",
            "video": {"channel": "Example", "duration": 20.25},
        },
    )
    original_rows = json.loads(
        (Path(saved["directory"]) / "segments.json").read_bytes()
    )
    doc = transcript_view.read(root, saved["source_id"])
    assert (
        doc.details
        == "Example · English (en-GB) · Auto captions (may contain errors) · Video 00:20 · 4 segments"
    )
    first, second = doc.blocks()
    assert (first.start, first.stop, first.prefix, first.text) == (
        0,
        2,
        "00:04  ",
        "Start with the error. Record the output.",
    )
    assert (second.start, second.stop, second.prefix, second.text) == (
        2,
        4,
        "00:11  ",
        "Compare the working example & the failing one. Keep both examples.",
    )
    for block in (first, second):
        for index, offset in enumerate(block.offsets, block.start):
            assert block.text[offset:].startswith(original_rows[index]["text"])
    assert " ".join(block.text for block in doc.blocks()) == " ".join(
        row["text"] for row in original_rows
    )
    timed = doc.blocks(timed=True)
    assert [block.text for block in timed] == [row["text"] for row in original_rows]
    assert [block.prefix.split()[0] for block in timed] == [
        row["id"] for row in original_rows
    ]
    assert timed[0].prefix == "s0001  00:00:04.500–00:00:06.620  "


def test_paragraph_limits_and_old_missing_metadata_without_regeneration(tmp_path):
    root = tmp_path.resolve()
    paragraphs = [f"Original term {index}: " + "detail " * 24 for index in range(34)]
    saved = archive.store(
        root, ("\n\n".join(paragraphs)).encode(), {"format": ".txt", "title": ""}
    )
    folder = Path(saved["directory"])
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.iterdir()}
    doc = transcript_view.read(root, saved["source_id"])
    assert doc.title == "Untitled transcript" and doc.url is None
    assert doc.details == "Language unknown · Caption type unknown · 34 segments"
    assert len(doc.blocks()) > 1 and all(
        len(block.text) <= 720 for block in doc.blocks()
    )
    assert all(not block.prefix for block in doc.blocks())
    assert [block.prefix for block in doc.blocks(timed=True)][:2] == [
        "s0001  ",
        "s0002  ",
    ]
    assert " ".join(block.text for block in doc.blocks()) == " ".join(
        " ".join(paragraphs).split()
    )
    assert before == {
        p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.iterdir()
    }


def test_reader_rejects_mismatched_checked_segments(tmp_path):
    root = tmp_path.resolve()
    saved = archive.store(
        root, b"Archived words.", {"format": ".txt", "title": "Old copy"}
    )
    rows = Path(saved["directory"]) / "segments.json"
    rows.chmod(0o600)
    rows.write_bytes(rows.read_bytes().replace(b"Archived", b"Modified"))
    with pytest.raises(archive.Failure, match="Archive integrity mismatch"):
        transcript_view.read(root, saved["source_id"])


def test_older_youtube_archive_uses_recorded_duration_without_changing_state(tmp_path):
    from knowquarry import collection, weekly

    root = tmp_path.resolve()
    vid, channel = "video000001", "UC" + "Z" * 22
    saved = archive.store(
        root,
        ROLLING,
        {
            "format": ".vtt",
            "normalizer": archive.YOUTUBE_ASR_VTT,
            "title": "Older archive",
            "video": {"provider": "youtube", "id": vid, "channel_id": channel},
        },
    )
    sub = collection.subscribe(root, "@example", collection.Preferences())["url"]
    with weekly.workspace_state(root) as db, db:
        db.execute("UPDATE subscriptions SET channel_id=? WHERE url=?", (channel, sub))
        db.execute(
            "INSERT INTO collection_items(subscription, video_id, facts, cutoff, state) VALUES (?, ?, ?, '2026-12-01', 'acquired')",
            (sub, vid, json.dumps({"duration": 1723})),
        )
    before = (root / "weekly.sqlite3").read_bytes()
    assert "Video 28:43" in transcript_view.read(root, saved["source_id"]).details
    assert (root / "weekly.sqlite3").read_bytes() == before
