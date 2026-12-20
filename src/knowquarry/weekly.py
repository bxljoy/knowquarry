"""The workspace's shared SQLite state and its lock.

Collection, subscriptions and Library deletion use it. The file names and the `jobs` table
come from the retired weekly queue (ADR 0004). They stay, so that existing workspaces need no
migration and older versions can still open them. Nothing runs these jobs any more.
"""

import fcntl
import sqlite3
from contextlib import closing, contextmanager

from .archive import Failure, inside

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
    # Hold the OS lock for the whole operation. The kernel releases it on exit.
    with inside(root, ".weekly.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure(
                "Another KnowQuarry operation is using this workspace"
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
                raise Failure("Unsupported workspace database schema")
            yield db
