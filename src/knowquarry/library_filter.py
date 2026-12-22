"""Which Library transcripts to show, and in which order. No UI, no AI, no writes.

One filter model for the Library, and later for search and Ask's scope (see XIA-98).
It only reads what `services.list_sources` already returns, and the tags joined to it.
"""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum

from . import engines
from .languages import language_key, language_name
from .tags import order

ALL = ""  # Any value: the same marker the language filter has always used.
LOCAL = "Local imports"  # As search names sources without a channel.
UNKNOWN_CHANNEL = "Unknown channel"  # A YouTube video whose channel isn't recorded.


class Notes(StrEnum):
    ANY = "any"
    NOTE = "note"  # A learning note, complete or partial.
    NONE = "none"  # No note at all.
    PREVIEW = "preview"  # Only an old preview, made without AI.


class Dates(StrEnum):
    ANY = "any"
    RANGE = "range"  # Published within since and until. Undated ones are left out.
    UNKNOWN = "unknown"  # No publication date recorded.


class Sort(StrEnum):
    TITLE = "title"
    NEWEST = "newest"
    OLDEST = "oldest"


NOTE_LABELS = {
    Notes.ANY: "Any note status",
    Notes.NOTE: "Has a learning note",
    Notes.NONE: "No note",
    Notes.PREVIEW: "Old preview only",
}
DATE_LABELS = {
    Dates.ANY: "Any date",
    Dates.RANGE: "Published between",
    Dates.UNKNOWN: "Unknown date",
}
SORT_LABELS = {
    Sort.TITLE: "Title A–Z",
    Sort.NEWEST: "Newest first",
    Sort.OLDEST: "Oldest first",
}


def channel_of(source):
    if source.channel:
        return source.channel
    return UNKNOWN_CHANNEL if source.video_id else LOCAL


def note_status(note):
    if note is None:
        return Notes.NONE
    return Notes.PREVIEW if note.runtime == engines.PREVIEW else Notes.NOTE


def _own_note(source):
    return source.note


@dataclass(frozen=True)
class LibraryFilter:
    language: str = ALL  # A language key, as `languages.language_key` gives it.
    channel: str = ALL  # A name from `channel_of`.
    tag: str = ALL
    notes: Notes = Notes.ANY
    dates: Dates = Dates.ANY
    since: date | None = None  # Inclusive. Either end may be open.
    until: date | None = None
    sort: Sort = Sort.TITLE

    @property
    def active(self):
        """Whether anything is left out. Sorting alone leaves everything in."""
        return replace(self, sort=Sort.TITLE) != LibraryFilter()

    def matches(self, source, note_for=_own_note):
        if self.language != ALL and language_key(source.language) != self.language:
            return False
        if self.channel != ALL and channel_of(source) != self.channel:
            return False
        if self.tag != ALL and self.tag not in source.tags:
            return False
        if self.notes is not Notes.ANY and note_status(note_for(source)) != self.notes:
            return False
        published = source.published_on
        if self.dates is Dates.UNKNOWN:
            return published is None
        if self.dates is Dates.RANGE:
            if published is None:
                return False
            if self.since and published < self.since:
                return False
            if self.until and published > self.until:
                return False
        return True

    def apply(self, sources, note_for=_own_note):
        chosen = [s for s in sources if self.matches(s, note_for)]
        return sort_sources(chosen, self.sort)

    def describe(self):
        """The active filters in a few words, or an empty text."""
        parts = []
        if self.language != ALL:
            parts.append(language_name(self.language))
        if self.channel != ALL:
            parts.append(self.channel)
        if self.tag != ALL:
            parts.append(f"Tag: {self.tag}")
        if self.notes is not Notes.ANY:
            parts.append(NOTE_LABELS[self.notes])
        if self.dates is Dates.UNKNOWN:
            parts.append("Unknown date")
        elif self.dates is Dates.RANGE:
            start = self.since.isoformat() if self.since else "…"
            end = self.until.isoformat() if self.until else "…"
            parts.append(f"{start} to {end}")
        if self.sort is not Sort.TITLE:
            parts.append(SORT_LABELS[self.sort])
        return " · ".join(parts)

    def keeps(self, sources):
        """This filter, without any choice that no longer matches a listed value."""
        language, channel, tag = self.language, self.channel, self.tag
        if language != ALL and language not in language_counts(sources):
            language = ALL
        if channel != ALL and channel not in channel_counts(sources):
            channel = ALL
        if tag != ALL and tag not in tag_counts(sources):
            tag = ALL
        return replace(self, language=language, channel=channel, tag=tag)


def sort_sources(sources, sort=Sort.TITLE):
    """Title order is the Library's own. Dated orders put undated transcripts last."""
    by_title = sorted(
        sources,
        key=lambda s: (s.title.casefold(), language_key(s.language), s.source_id),
    )
    if sort is Sort.TITLE:
        return by_title
    dated = [s for s in by_title if s.published_on is not None]
    undated = [s for s in by_title if s.published_on is None]
    # Stable sorts keep title order among transcripts of the same day.
    dated.sort(key=lambda s: s.published_on, reverse=sort is Sort.NEWEST)
    return dated + undated


def language_counts(sources):
    return Counter(language_key(source.language) for source in sources)


def channel_counts(sources):
    return Counter(channel_of(source) for source in sources)


def tag_counts(sources):
    """Transcripts per tag: a tagged video counts once for each of its languages."""
    return Counter(tag for source in sources for tag in source.tags)


def tag_options(sources):
    counts = tag_counts(sources)
    return [("Any tag, or none", ALL)] + [
        (f"{name} ({counts[name]:,})", name) for name in order(counts)
    ]


def channel_options(sources):
    """Named channels by name, then local imports and unknown channels."""
    counts = channel_counts(sources)
    order = sorted(
        counts,
        key=lambda name: (
            name in (LOCAL, UNKNOWN_CHANNEL),
            name == UNKNOWN_CHANNEL,
            name.casefold(),
        ),
    )
    return [(f"All channels ({len(sources)})", ALL)] + [
        (f"{name} ({counts[name]:,})", name) for name in order
    ]


def note_options(sources, note_for=_own_note):
    counts = Counter(note_status(note_for(source)) for source in sources)
    return [
        (
            NOTE_LABELS[status]
            if status is Notes.ANY
            else f"{NOTE_LABELS[status]} ({counts[status]:,})",
            status,
        )
        for status in Notes
        if status is Notes.ANY or counts[status] or status is not Notes.PREVIEW
    ]


def shown(count, total):
    noun = "transcript" if total == 1 else "transcripts"
    if count == total:
        return f"{total:,} {noun}"
    return f"{count:,} of {total:,} {noun}"
