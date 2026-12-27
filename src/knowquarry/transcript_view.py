"""Read checked archive data and derive transcript views without rewriting it."""

import json
import math
from dataclasses import dataclass, replace

from . import archive
from .languages import language_name
from .note_render import clean, source_url
from .services import recorded_video_duration, transcript_folder


def compact_time(ms):
    stamp = archive.stamp(ms).split(".")[0]
    return stamp.removeprefix("00:")


def _text(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _shown(value):
    return _text(clean(value)) if isinstance(value, str) else ""


@dataclass(frozen=True)
class Segment:
    id: str
    start_ms: int | None
    end_ms: int | None
    text: str


@dataclass(frozen=True)
class Block:
    start: int  # Inclusive index in the archived segment list.
    stop: int  # Exclusive.
    prefix: str
    text: str
    offsets: tuple[
        int, ...
    ]  # Offset of every underlying segment's text within the block.


@dataclass(frozen=True)
class Transcript:
    title: str
    details: str
    url: str | None
    segments: tuple[Segment, ...]

    def blocks(self, timed=False):
        if timed:
            return tuple(
                _block(self.segments, i, i + 1, True) for i in range(len(self.segments))
            )
        blocks = []
        start, chars = 0, 0
        for i, current in enumerate(self.segments):
            previous = self.segments[i - 1] if i else None
            if i > start and _paragraph_break(
                self.segments[start], previous, current, chars, i - start
            ):
                blocks.append(_block(self.segments, start, i, False))
                start, chars = i, 0
            chars += len(current.text) + 1
        blocks.append(_block(self.segments, start, len(self.segments), False))
        return tuple(blocks)


def _paragraph_break(first, last, next_segment, chars, count):
    pause = (
        last.end_ms is not None
        and next_segment.start_ms is not None
        and next_segment.start_ms - last.end_ms >= 1_200
    )
    elapsed = (
        first.start_ms is not None
        and next_segment.start_ms is not None
        and next_segment.start_ms - first.start_ms >= 45_000
    )
    sentence = last.text.rstrip("\"'”’)]").endswith((".", "?", "!", "。", "？", "！"))
    return (
        pause
        or elapsed
        or count >= 24
        or chars + len(next_segment.text) > 720
        or (chars >= 320 and sentence)
    )


def _block(segments, start, stop, timed):
    first = segments[start]
    words, offsets, length = [], [], 0
    for segment in segments[start:stop]:
        offsets.append(length)
        words.append(segment.text)
        length += len(segment.text) + 1
    if timed:
        prefix = first.id
        if first.start_ms is not None:
            prefix += f"  {archive.stamp(first.start_ms)}–{archive.stamp(first.end_ms)}"
    else:
        prefix = compact_time(first.start_ms) if first.start_ms is not None else ""
    return Block(
        start, stop, prefix + "  " if prefix else "", " ".join(words), tuple(offsets)
    )


def _segment(row):
    sid, start, end, text = row["id"], row["start_ms"], row["end_ms"], row["text"]
    if not isinstance(sid, str) or not isinstance(text, str) or not _text(text):
        raise archive.Failure("Invalid archived transcript segment.")
    if (start, end) != (None, None) and not (
        type(start) is int and type(end) is int and 0 <= start <= end
    ):
        raise archive.Failure("Invalid archived transcript time range.")
    return Segment(sid, start, end, _text(text))


def load(folder, source_id):
    """Verified metadata and segments of one archived transcript.

    As archived. Use `readable`, `title` and `publisher` for what is shown.
    """
    # Normalized JSON contains structural overhead relative to the original input.
    checks = json.loads(archive.bounded(archive.inside(folder, "checksums.json")))

    def checked(name, limit):
        raw = archive.bounded(archive.inside(folder, name), limit)
        if archive.digest(raw) != checks.get(name):
            raise archive.Failure("Archive integrity mismatch.")
        return json.loads(raw)

    metadata = checked("metadata.json", 2_000_000)
    segments = tuple(_segment(row) for row in checked("segments.json", 20_000_000))
    if metadata.get("source_id") != source_id or not segments:
        raise archive.Failure("Archived transcript is unavailable.")
    timed = [segment.start_ms for segment in segments if segment.start_ms is not None]
    if timed != sorted(timed):
        raise archive.Failure("Archived segments are out of order.")
    return metadata, segments


def readable(segments):
    """The segments with text that is safe to show.

    One with nothing left to read stays, empty: places are counted in segments.
    """
    return tuple(
        segment
        if clean(segment.text) == segment.text
        else replace(segment, text=_shown(segment.text))
        for segment in segments
    )


def title(metadata):
    return _shown(metadata.get("title")) or "Untitled transcript"


def publisher(metadata):
    video = metadata.get("video") or {}
    return _shown(
        video.get("channel") or metadata.get("publisher") or metadata.get("channel")
    )


def read(workspace, source_id):
    metadata, segments = load(transcript_folder(workspace, source_id), source_id)
    video = metadata.get("video") or {}
    language = language_name(metadata.get("language"), unknown="Language unknown")
    captions = {
        "manual": "Manual captions",
        "auto": "Auto captions (may contain errors)",
    }.get(metadata.get("caption_type"), "Caption type unknown")
    duration = next(
        (
            seconds
            for seconds in (
                video.get("duration_seconds"),
                video.get("duration"),
                metadata.get("duration_seconds"),
                metadata.get("duration"),
            )
            if type(seconds) in (int, float) and 0 < seconds < math.inf
        ),
        None,
    )
    if duration is None:
        duration = recorded_video_duration(workspace, video)
    duration_label = f"Video {compact_time(int(duration) * 1000)}" if duration else ""
    details = " · ".join(
        filter(
            None,
            (
                publisher(metadata),
                language,
                captions,
                duration_label,
                f"{len(segments):,} segments",
            ),
        )
    )
    url = source_url(video.get("url")) or source_url(metadata.get("origin"))
    return Transcript(title(metadata), details, url, readable(segments))
