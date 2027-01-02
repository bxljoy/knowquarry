"""Full-text search over the archive, with an in-memory index that is never stored.

The archive stays the source of truth. Each scope is indexed on first use, and every
search first picks up sources that were added, changed, trashed or restored. Nothing
here writes to the workspace, calls a model or uses the network. See ADR 0007.
"""

import math
import re
import sqlite3
import threading
from array import array
from bisect import bisect_left, bisect_right
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path

from . import engines, note_access, services, transcript_view
from .archive import (
    NOTES,
    TRANSCRIPTS,
    Failure,
    entries,
    inside,
    is_folder,
    segment_id,
    stamp,
)
from .note_render import HEADINGS

LOCAL = "Local imports"
APART = "Words found in separate passages"
HINT = "Type one or more words to search for."
MAX_TERMS = 20
PASSAGES = 3  # Matching passages shown for each source.
TITLE_WEIGHT = 5.0
TOKENIZER = "porter unicode61 remove_diacritics 2"
NOTE_FILES = (
    "checksums.json",
    "analysis.json",
    "manifest.json",
    "validation.json",
    "learning-notes.md",
)
SOURCE_FILES = ("checksums.json", "metadata.json", "segments.json")
# FTS5's tokenizer treats a run of these scripts as one word, so match them as text.
UNSPACED = re.compile(
    "[\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
    "\uf900-\ufaff\uff66-\uff9f\U00020000-\U0003ffff]"
)
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class Scope(StrEnum):
    NOTES = "notes"
    TRANSCRIPTS = "transcripts"


class Unavailable(Failure):
    """This Python's SQLite was built without FTS5."""


class Cancelled(Exception):
    """The caller stopped waiting while the index was being prepared."""


@dataclass(frozen=True)
class Match:
    snippet: tuple[tuple[str, bool], ...]  # Text pieces; True marks matching words.
    segments: tuple[str, ...]  # The matching segment, or those a statement cites.
    start_ms: int | None = None
    section: str | None = None
    kind: str | None = None


@dataclass(frozen=True)
class Hit:
    source_id: str
    title: str
    channel: str
    published_on: date | None
    note: Path | None
    together: bool  # Every word is in one passage, rather than in separate ones.
    matches: tuple[Match, ...]


@dataclass(frozen=True)
class Results:
    hits: tuple[Hit, ...] = ()
    together: int = 0  # Matching sources before the limit is applied.
    apart: int = 0
    undated: int = 0  # Matching sources left out because their date is unknown.
    unavailable: int = 0  # Sources whose files are missing or damaged.
    hint: str = ""


@dataclass
class _Entry:
    fingerprint: tuple
    damaged: bool = False
    first: int = 0  # Passages of one source use consecutive row IDs.
    count: int = 0
    title: str = ""
    channel: str = LOCAL
    published_on: date | None = None
    note: Path | None = None
    video_id: str | None = None
    places: list = field(default_factory=list)
    starts: array | None = None  # Segment start times, -1 when untimed.


@dataclass(frozen=True)
class Source:
    """What evidence needs to know about one indexed source."""

    key: str
    title: str
    channel: str
    published_on: date | None
    video_id: str | None
    note: Path | None  # The newest valid note, in the notes scope.
    passages: int
    damaged: bool


@dataclass(frozen=True)
class Pool:
    """Every passage of one scope that contains any of the terms, in its body.

    `scores` holds each passage's raw score for each term it contains, by term index:
    a BM25 value for words (lower is better) and an occurrence count for unspaced text.
    """

    terms: tuple
    passages: int  # In the whole scope, for weighting rare terms.
    frequency: tuple  # Passages containing each term.
    scores: dict  # (key, position) -> {term index: raw score}
    sources: dict  # key -> Source


@dataclass(frozen=True)
class Passage:
    text: str
    place: tuple  # (section, kind, refs) for a note item; (first, last segment, start ms) for a paragraph.


class _Table:
    def __init__(self):
        self.entries = {}
        self.firsts = []
        self.owners = []
        self.next_row = 1

    def owner(self, row):
        return self.owners[bisect_right(self.firsts, row) - 1]


def available():
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(body)")
        except sqlite3.OperationalError:
            return False
    return True


def parse(text):
    """Plain words and quoted phrases. Nothing is ever read as FTS5 syntax."""
    terms = {}
    for phrase, word in re.findall(r'"([^"]*)"|([^\s"]+)', CONTROL.sub(" ", text)):
        term = " ".join((phrase or word).split())
        if any(char.isalnum() for char in term):
            terms.setdefault(term.casefold(), term)
    if len(terms) > MAX_TERMS:
        raise Failure(f"Search for at most {MAX_TERMS} words at a time.")
    return tuple(terms.values())


def _quoted(term):
    return '"' + term.replace('"', '""') + '"'


def _stat(path):
    try:
        info = path.stat()
        return info.st_mtime_ns, info.st_size, info.st_ino
    except OSError:
        return None


def _published(metadata):
    try:
        return date.fromisoformat((metadata.get("video") or {})["published_on"])
    except (KeyError, TypeError, ValueError):
        return None


class Index:
    """One workspace's search index. Safe to use from several threads."""

    def __init__(self, workspace):
        self.workspace = workspace
        self._lock = threading.Lock()
        self._tables = {scope: _Table() for scope in Scope}
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            for scope in Scope:
                self._db.execute(
                    f"CREATE VIRTUAL TABLE {scope} USING fts5(title, body, tokenize='{TOKENIZER}')"
                )
        except sqlite3.OperationalError as exc:
            self._db.close()
            raise Unavailable(
                "Search needs SQLite with FTS5, which this Python does not include. "
                "Reinstall KnowQuarry with a standard Python 3.11 or newer, for example "
                "`uv tool install --python 3.12 --reinstall knowquarry`."
            ) from exc

    def close(self):
        with self._lock:
            self._db.close()

    def refresh(self, scope, *, progress=None, cancel=None):
        """Bring one scope up to date, reading only sources whose files changed."""
        with self._lock:
            self._refresh(Scope(scope), progress, cancel)

    def pool(self, scope, terms, *, progress=None, cancel=None):
        """Passages matching any term, for ranking elsewhere. Titles are not searched."""
        scope = Scope(scope)
        with self._lock:
            self._refresh(scope, progress, cancel)
            table = self._tables[scope]
            found = [self._body_scores(scope, term) for term in terms]
            scores = {}
            for index, rows in enumerate(found):
                for row, score in rows.items():
                    key = table.owner(row)
                    position = row - table.entries[key].first
                    scores.setdefault((key, position), {})[index] = score
            return Pool(
                tuple(terms),
                sum(entry.count for entry in table.entries.values()),
                tuple(len(rows) for rows in found),
                scores,
                {
                    key: Source(
                        key,
                        entry.title,
                        entry.channel,
                        entry.published_on,
                        entry.video_id,
                        entry.note,
                        entry.count,
                        entry.damaged,
                    )
                    for key, entry in table.entries.items()
                },
            )

    def passages(self, scope, wanted):
        """The text and place of chosen passages. One that changed since is left out."""
        scope = Scope(scope)
        chosen = {}
        with self._lock:
            table = self._tables[scope]
            for key, position in wanted:
                entry = table.entries.get(key)
                if entry is None or not 0 <= position < entry.count:
                    continue
                (body,) = self._db.execute(
                    f"SELECT body FROM {scope} WHERE rowid = ?",  # noqa: S608 - the table name is a Scope member
                    (entry.first + position,),
                ).fetchone()
                place = entry.places[position]
                if entry.starts is not None:
                    start, offsets = place
                    time = entry.starts[start]
                    place = (
                        start,
                        start + len(offsets) - 1,
                        None if time < 0 else time,
                    )
                chosen[key, position] = Passage(body, place)
        return chosen

    def channels(self, scope):
        with self._lock:
            entries = self._tables[Scope(scope)].entries.values()
            names = {entry.channel for entry in entries if entry.count}
        return sorted(names, key=lambda name: (name == LOCAL, name.casefold()))

    def search(
        self,
        scope,
        text,
        *,
        channel=None,
        since=None,
        until=None,
        limit=20,
        progress=None,
        cancel=None,
    ):
        scope, terms = Scope(scope), parse(text)
        with self._lock:
            self._refresh(scope, progress, cancel)
            table = self._tables[scope]
            unavailable = sum(entry.damaged for entry in table.entries.values())
            if not terms:
                return Results(unavailable=unavailable, hint=HINT)
            groups = [], []
            undated = 0
            for group, found in zip(groups, self._rank(scope, terms), strict=True):
                for key, (score, rows) in found.items():
                    entry = table.entries[key]
                    if channel and entry.channel.casefold() != channel.casefold():
                        continue
                    published = entry.published_on
                    if (since or until) and published is None:
                        undated += 1
                        continue
                    if (since and published < since) or (until and published > until):
                        continue
                    newest = -published.toordinal() if published else 0
                    group.append((score, newest, key, rows))
                group.sort(key=lambda found: found[:3])
            together, apart = groups
            chosen = [(True, *row) for row in together] + [
                (False, *row) for row in apart
            ]
            return Results(
                tuple(
                    self._hit(scope, key, terms, rows, joined)
                    for joined, _, _, key, rows in chosen[:limit]
                ),
                len(together),
                len(apart),
                undated,
                unavailable,
            )

    # Everything below runs with the lock held.

    def _refresh(self, scope, progress, cancel):
        table = self._tables[scope]
        root = services.workspace_root(self.workspace)
        found = dict(self._scan(root, scope))
        for key in table.entries.keys() - found.keys():
            self._remove(scope, key)
        changed = [
            key
            for key, fingerprint in found.items()
            if key not in table.entries or table.entries[key].fingerprint != fingerprint
        ]
        for done, key in enumerate(changed):
            if cancel is not None and cancel.is_set():
                raise Cancelled
            if progress is not None:
                progress(done, len(changed))
            self._remove(scope, key)
            entry = _Entry(found[key])
            try:
                passages = (
                    self._statements(root, key, entry)
                    if scope is Scope.NOTES
                    else self._paragraphs(root, key, entry)
                )
            except (
                Failure,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ):
                entry.damaged, passages = True, ()
            self._add(scope, key, entry, passages)

    def _scan(self, root, scope):
        sources = inside(root, "sources", "local")
        base = sources if scope is Scope.TRANSCRIPTS else inside(root, "analyses")
        what = TRANSCRIPTS if scope is Scope.TRANSCRIPTS else NOTES
        for folder in entries(base, what):
            if not services.HEX.fullmatch(folder.name) or not is_folder(folder, what):
                continue
            if scope is Scope.TRANSCRIPTS:
                yield folder.name, tuple(_stat(folder / name) for name in SOURCE_FILES)
                continue
            bundles = tuple(
                (bundle.name, *(_stat(bundle / name) for name in NOTE_FILES))
                for bundle in entries(folder, NOTES)
                if services.HEX.fullmatch(bundle.name) and is_folder(bundle, NOTES)
            )
            if bundles:
                source = sources / folder.name
                yield (
                    folder.name,
                    (*(_stat(source / name) for name in SOURCE_FILES), bundles),
                )

    def _statements(self, root, key, entry):
        """The newest analysis, as in the Library, leaving out offline previews."""
        bundles = entry.fingerprint[-1]
        # A missing note sorts first, so it is reported instead of hidden by an older one.
        newest = sorted(
            bundles,
            key=lambda item: item[-1][0] if item[-1] else math.inf,
            reverse=True,
        )
        for name, *_ in newest:
            path = inside(root, "analyses", key, name) / "learning-notes.md"
            _, _, _, metadata, manifest, candidate, _ = note_access.note_assets(
                self.workspace, path
            )
            if manifest["runtime"] == engines.PREVIEW:
                continue
            self._describe(entry, metadata)
            entry.note = path
            items = candidate["items"]
            entry.places = [
                (item["section"], item["kind"], tuple(item["refs"])) for item in items
            ]
            return [item["text"] for item in items]
        return []

    def _paragraphs(self, root, key, entry):
        metadata, segments = transcript_view.load(
            inside(root, "sources", "local", key), f"local:{key}"
        )
        if any(row.id != segment_id(i) for i, row in enumerate(segments)):
            raise Failure("Unexpected archived segment IDs.")
        # Cleaned before the offsets are taken, so that they match the indexed text.
        shown = transcript_view.readable(segments)
        blocks = transcript_view.Transcript("", "", None, shown).blocks()
        self._describe(entry, metadata)
        entry.starts = array(
            "q", (-1 if row.start_ms is None else row.start_ms for row in segments)
        )
        entry.places = [(block.start, array("I", block.offsets)) for block in blocks]
        return [block.text for block in blocks]

    def _describe(self, entry, metadata):
        entry.title = transcript_view.title(metadata)
        entry.channel = transcript_view.publisher(metadata) or LOCAL
        entry.published_on = _published(metadata)
        video = metadata.get("video")
        vid = video.get("id") if isinstance(video, dict) else None
        entry.video_id = vid if isinstance(vid, str) and vid else None

    def _add(self, scope, key, entry, passages):
        table = self._tables[scope]
        entry.first, entry.count = table.next_row, len(passages)
        table.entries[key] = entry
        if not passages:
            return
        self._db.executemany(
            f"INSERT INTO {scope}(rowid, title, body) VALUES (?, ?, ?)",  # noqa: S608 - the table name is a Scope member
            (
                # Replacing control characters one for one keeps segment offsets valid.
                (entry.first + i, entry.title, CONTROL.sub(" ", text))
                for i, text in enumerate(passages)
            ),
        )
        table.firsts.append(entry.first)
        table.owners.append(key)
        table.next_row += len(passages)

    def _remove(self, scope, key):
        table = self._tables[scope]
        entry = table.entries.pop(key, None)
        if entry is None or not entry.count:
            return
        self._db.execute(
            f"DELETE FROM {scope} WHERE rowid BETWEEN ? AND ?",  # noqa: S608 - the table name is a Scope member
            (entry.first, entry.first + entry.count - 1),
        )
        position = bisect_left(table.firsts, entry.first)
        del table.firsts[position], table.owners[position]

    def _scores(self, scope, term):
        """Every passage containing one term. Lower scores are better, as in BM25."""
        if not UNSPACED.search(term):
            return dict(
                self._db.execute(
                    f"SELECT rowid, bm25({scope}, {TITLE_WEIGHT}, 1.0) FROM {scope} WHERE {scope} MATCH ?",  # noqa: S608 - the table name is a Scope member
                    (_quoted(term),),
                )
            )
        count = (
            "(length({0}) - length(replace(lower({0}), lower(?1), ''))) / length(?1)"
        )
        score = f"{TITLE_WEIGHT} * ({count.format('title')}) + ({count.format('body')})"
        return {
            row: -value
            for row, value in self._db.execute(
                f"SELECT rowid, {score} AS score FROM {scope} WHERE score > 0",  # noqa: S608 - only Scope members and constants
                (term,),
            )
        }

    def _body_scores(self, scope, term):
        """As `_scores`, for the passage text alone."""
        if not UNSPACED.search(term):
            return dict(
                self._db.execute(
                    f"SELECT rowid, bm25({scope}, 0.0, 1.0) FROM {scope} WHERE {scope} MATCH ?",  # noqa: S608 - the table name is a Scope member
                    ("body : " + _quoted(term),),
                )
            )
        count = (
            "(length(body) - length(replace(lower(body), lower(?1), ''))) / length(?1)"
        )
        return dict(
            self._db.execute(
                f"SELECT rowid, {count} AS score FROM {scope} WHERE score > 0",  # noqa: S608 - only Scope members and constants
                (term,),
            )
        )

    def _rank(self, scope, terms):
        """Sources with every term in one passage, then those with them apart.

        Each maps a source key to its best score and its passages, best first.
        """
        table = self._tables[scope]
        found = [self._scores(scope, term) for term in terms]
        shared = set(found[0]).intersection(*found[1:])
        together = {}
        for row in shared:
            # BM25 adds up over terms, so this is the score of the whole query.
            score = sum(scores[row] for scores in found)
            together.setdefault(table.owner(row), []).append((score, row))
        together = {
            key: (min(rows)[0], [row for _, row in sorted(rows)])
            for key, rows in together.items()
        }
        if len(terms) == 1:
            return together, {}
        best = []
        for scores in found:
            rows = {}
            for row, score in scores.items():
                key = table.owner(row)
                if key not in together:
                    rows.setdefault(key, []).append((score, row))
            best.append(rows)
        apart = {}
        for key in set(best[0]).intersection(*best[1:]):
            # Show the best passage for each term before any second one.
            ranked = [sorted(rows[key]) for rows in best]
            score = sum(rows[0][0] for rows in ranked)
            order = [
                rows[i][1]
                for i in range(max(map(len, ranked)))
                for rows in ranked
                if i < len(rows)
            ]
            apart[key] = score, list(dict.fromkeys(order))
        return together, apart

    def _hit(self, scope, key, terms, rows, joined):
        entry = self._tables[scope].entries[key]
        matches = []
        for row in rows:
            body, spans = self._spans(scope, row, terms)
            if not spans:  # Only the title matched.
                continue
            matches.append(self._match(entry, row - entry.first, body, spans))
            if len(matches) == PASSAGES:
                break
        return Hit(
            f"local:{key}",
            entry.title,
            entry.channel,
            entry.published_on,
            entry.note if scope is Scope.NOTES else self._note(key),
            joined,
            tuple(matches),
        )

    def _match(self, entry, position, body, spans):
        pieces = snippet(body, spans)
        place = entry.places[position]
        if entry.starts is None:
            section, kind, refs = place
            return Match(pieces, refs, section=section, kind=kind)
        start, offsets = place
        segment = start + bisect_right(offsets, spans[0][0]) - 1
        time = entry.starts[segment]
        return Match(pieces, (segment_id(segment),), None if time < 0 else time)

    def _note(self, key):
        root = services.workspace_root(self.workspace)
        for note in services.recent_notes(root, limit=None, source_key=key):
            if note.runtime != engines.PREVIEW:
                return note.path
        return None

    def _spans(self, scope, row, terms):
        """Where the terms occur in one passage's body, merged and in order."""
        body = self._db.execute(
            f"SELECT body FROM {scope} WHERE rowid = ?",  # noqa: S608 - the table name is a Scope member
            (row,),
        ).fetchone()[0]
        spans = []
        words = [term for term in terms if not UNSPACED.search(term)]
        if words:
            marked = self._db.execute(
                f"SELECT highlight({scope}, 1, char(1), char(2)) FROM {scope} WHERE {scope} MATCH ? AND rowid = ?",  # noqa: S608 - the table name is a Scope member
                (" OR ".join(map(_quoted, words)), row),
            ).fetchone()
            position = 0
            for piece in re.split("([\x01\x02])", marked[0] if marked else ""):
                if piece == "\x01":
                    opened = position
                elif piece == "\x02":
                    spans.append((opened, position))
                else:
                    position += len(piece)
        for term in terms:
            if UNSPACED.search(term):
                spans.extend(
                    found.span()
                    for found in re.finditer(re.escape(term), body, re.IGNORECASE)
                )
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = merged[-1][0], max(end, merged[-1][1])
            else:
                merged.append((start, end))
        return body, merged


def counted(scope, count):
    name = "learning note" if scope is Scope.NOTES else "transcript"
    return f"{count} {name}{'' if count == 1 else 's'}"


def summary(scope, results):
    """One line on what was found."""
    if results.hint:
        return results.hint
    total, shown = results.together + results.apart, len(results.hits)
    if not total:
        name = "learning notes" if scope is Scope.NOTES else "transcripts"
        return f"No matches in {name}."
    more = f", showing the first {shown}" if shown < total else ""
    return f"Found in {counted(scope, total)}{more}"


def notices(scope, results):
    """What the results leave out, so nothing is skipped silently."""
    found = []
    if results.undated:
        found.append(
            f"Left out {counted(scope, results.undated)} with no known publication date."
        )
    if results.unavailable:
        found.append(
            f"Could not search {counted(scope, results.unavailable)}: files are missing or damaged."
        )
    return found


def details(scope, hit):
    parts = [hit.channel]
    if hit.published_on:
        parts.append(hit.published_on.isoformat())
    if scope is Scope.TRANSCRIPTS:
        parts.append("Has note" if hit.note else "No note")
    return " · ".join(parts)


def place(match):
    """Where a match is: its note section and kind, or its transcript time."""
    if match.section is not None:
        heading = HEADINGS.get(match.section, match.section)
        return f"{heading} · {match.kind.replace('_', ' ')}"
    return stamp(match.start_ms).split(".")[0] or match.segments[0]


def snippet(body, spans, before=60, length=200):
    """A short excerpt around the first match, cut between words where possible."""
    start = max(0, spans[0][0] - before)
    if start:
        space = body.find(" ", start, spans[0][0])
        start = space + 1 if space >= 0 else start
    end = min(len(body), max(start + length, spans[0][1]))
    if end < len(body):
        space = body.rfind(" ", spans[0][1], end)
        end = space if space >= 0 else end
    pieces, position = [("…", False)] if start else [], start
    for left, right in spans:
        if right > end:
            break
        pieces += [(body[position:left], False), (body[left:right], True)]
        position = right
    pieces.append((body[position:end] + ("…" if end < len(body) else ""), False))
    return tuple(piece for piece in pieces if piece[0])
