"""Personal tags, kept apart from the archives (ADR 0010). No UI, no AI, no network.

They live in `.knowquarry/library.sqlite3`, which has its own version and which
version 0.4.0 and older ignore. Tagging never takes the workspace, batch or runtime
lock: SQLite's own short transactions are enough, so it works during an analysis.
"""

import os
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace

from .archive import Failure, inside

VERSION = 1
NAME_LIMIT = 40
WAIT_SECONDS = 5
SCHEMA = (
    "CREATE TABLE tags (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL)",
    """CREATE TABLE tagged (
        item TEXT NOT NULL, tag INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
        PRIMARY KEY (item, tag)) WITHOUT ROWID""",
    f"PRAGMA user_version = {VERSION}",
)
UNUSED = "DELETE FROM tags WHERE id NOT IN (SELECT tag FROM tagged)"
WHERE = ".knowquarry/library.sqlite3"
GONE = "That tag no longer exists."


class TagExists(Failure):
    """Renaming would merge two tags. Nothing was changed."""

    def __init__(self, name):
        super().__init__(f"There is already a tag named {name}.")
        self.name = name


@dataclass(frozen=True)
class Tags:
    """What the file said when it was read: tag names by item."""

    items: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def join(self, sources):
        """The same sources, each with its tags. Tags of deleted items match nothing."""
        return [
            replace(source, tags=self.items.get(item_of(source), ()))
            for source in sources
        ]


def item_of(source):
    """A video's languages share their tags. Other sources have their own."""
    return f"video:{source.video_id}" if source.video_id else source.source_id


def fold(name):
    """What makes two names the same tag: case and character width don't count."""
    folded = unicodedata.normalize("NFKC", name).casefold()
    return unicodedata.normalize("NFKC", folded)


def clean(text):
    """A tag name as it is saved, or a Failure that says what is wrong."""
    name = " ".join(unicodedata.normalize("NFC", text).split())
    if not name:
        raise Failure("Type a tag name.")
    if len(name) > NAME_LIMIT:
        raise Failure(f"A tag can have up to {NAME_LIMIT} characters.")
    if "," in name or "，" in name or not name.isprintable():
        raise Failure("A tag can't contain commas or invisible characters.")
    return name


def order(names):
    return tuple(sorted(names, key=lambda name: (fold(name), name)))


def _damaged():
    return Failure(
        f"The tag file {WHERE} is damaged, so tags are off. "
        "It was left unchanged, and nothing else is affected."
    )


def _failure(exc):
    code = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return Failure("Tags are being changed in another window. Try again.")
    if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_ERROR):
        return _damaged()
    return Failure(
        f"Could not use the tag file {WHERE}. Check access to the workspace and free space."
    )


def _path(root):
    return inside(root, ".knowquarry", "library.sqlite3")


def _existing(root):
    """The file's path, or None if there is no file. A folder may refuse even that."""
    try:
        path = _path(root)
        path.stat()  # Not exists(): since Python 3.14 it calls a refusal "no file".
        return path
    except (FileNotFoundError, NotADirectoryError):
        return None
    # A loop of links is a RuntimeError before Python 3.13, and an OSError since.
    except (OSError, RuntimeError) as exc:
        raise _failure(exc) from exc


@contextmanager
def _open(path):
    # Even reading opens it for writing where allowed: after a crash, SQLite must
    # first roll back what was left half done. A read-only file is still readable.
    try:
        with closing(
            sqlite3.connect(
                path.as_uri() + "?mode=rw",
                uri=True,
                timeout=WAIT_SECONDS,
                isolation_level=None,
            )
        ) as db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db
    except (sqlite3.Error, OSError) as exc:
        raise _failure(exc) from exc


def _version(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION:
        raise Failure(
            f"The tag file {WHERE} was saved by a newer KnowQuarry, so tags are off. "
            "It was left unchanged."
        )
    if (
        version < VERSION
        and db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    ):
        raise Failure(f"The file {WHERE} isn't a KnowQuarry tag file. Tags are off.")
    return version


def read(root):
    """Every saved tag. No file yet means no tags; an unusable one is a Failure."""
    if (path := _existing(root)) is None:
        return Tags()
    with _open(path) as db:
        if not _version(db):
            return Tags()  # Created, but nothing was saved yet.
        rows = db.execute(
            "SELECT tagged.item, tags.name FROM tagged JOIN tags ON tags.id = tagged.tag"
        ).fetchall()
    found = {}
    for item, name in rows:
        if not isinstance(item, str) or not _saved_name(name):
            raise _damaged()  # Edited by something else. Don't guess what it meant.
        found.setdefault(item, []).append(name)
    return Tags({item: order(names) for item, names in found.items()})


def _saved_name(name):
    try:
        return isinstance(name, str) and clean(name) == name
    except Failure:
        return False


@contextmanager
def _change(root):
    """One transaction: everything in it is saved, or nothing."""
    try:
        path = _path(root)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        os.close(os.open(path, os.O_RDONLY | os.O_CREAT, 0o600))
    except (OSError, RuntimeError) as exc:
        raise _failure(exc) from exc
    with _open(path) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if not _version(db):
                for statement in SCHEMA:
                    db.execute(statement)
            yield db
            db.execute(UNUSED)
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise


def _prune(db, known, living):
    """Drop the tags of deleted items, such as those an older version deleted.

    Always first in a change, so that a tag nobody can see affects neither names nor
    merges. Returns the items that are out of sight but must be kept.

    `living` lists what remains, and says whether the list is complete. It reads the whole
    Library, so it is asked only about items the caller doesn't know, and inside the
    transaction: nobody can tag a new import between the listing and the cleanup.
    """
    gone = {row[0] for row in db.execute("SELECT DISTINCT item FROM tagged")} - known
    if gone:
        items, complete = living()
        gone -= items
        if not complete:
            return gone
        db.executemany("DELETE FROM tagged WHERE item = ?", ((item,) for item in gone))
        db.execute(UNUSED)
    return frozenset()


def _find(db, name, hidden):
    """A tag's ID and name, and whether any transcript in sight has it."""
    row = db.execute(
        "SELECT id, name FROM tags WHERE key = ?", (fold(name),)
    ).fetchone()
    if row is None:
        return None, name, False
    items = db.execute("SELECT item FROM tagged WHERE tag = ?", row[:1])
    return *row, any(item not in hidden for (item,) in items)


def change(root, items, add=(), remove=(), *, known=frozenset(), living):
    """Add and remove tags on several items at once."""
    items = tuple(dict.fromkeys(items))
    add = {fold(name): name for name in reversed([clean(name) for name in add])}
    remove = {fold(name) for name in remove}
    with _change(root) as db:
        hidden = _prune(db, known, living)
        db.executemany(
            """DELETE FROM tagged WHERE item = ?
               AND tag = (SELECT id FROM tags WHERE key = ?)""",
            ((item, key) for item in items for key in remove),
        )
        for key, name in add.items():
            # A tag keeps the spelling it was first saved with, while anything has it.
            tag, _, seen = _find(db, name, hidden)
            if tag is None:
                db.execute("INSERT INTO tags(key, name) VALUES (?, ?)", (key, name))
            elif not seen:
                db.execute("UPDATE tags SET name = ? WHERE id = ?", (name, tag))
            db.executemany(
                """INSERT OR IGNORE INTO tagged(item, tag)
                   SELECT ?, id FROM tags WHERE key = ?""",
                ((item, key) for item in items),
            )


def rename(root, old, new, *, merge=False, known=frozenset(), living):
    """Rename a tag everywhere. Returns its name now. Merging must be asked for."""
    name = clean(new)
    if _existing(root) is None:
        raise Failure(GONE)
    with _change(root) as db:
        hidden = _prune(db, known, living)
        source, _, seen = _find(db, old, hidden)
        if not seen:
            raise Failure(GONE)
        target, current, taken = _find(db, name, hidden)
        if target not in (None, source):
            if taken and not merge:
                raise TagExists(current)
            db.execute(
                """INSERT OR IGNORE INTO tagged(item, tag)
                   SELECT item, ? FROM tagged WHERE tag = ?""",
                (target, source),
            )
            db.execute("DELETE FROM tagged WHERE tag = ?", (source,))
            if taken:
                return current
            source = (
                target  # Only hidden transcripts had it, so the new spelling counts.
            )
        db.execute(
            "UPDATE tags SET key = ?, name = ? WHERE id = ?", (fold(name), name, source)
        )
        return name


def forget(root, source_ids, *, living):
    """After a deletion: drop tags that no remaining transcript has."""
    if _existing(root) is None:
        return
    with _change(root) as db:
        # A source's own tags are certainly over. A video may have other languages.
        db.executemany("DELETE FROM tagged WHERE item = ?", ((s,) for s in source_ids))
        _prune(db, frozenset(), living)
