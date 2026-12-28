"""The jobs, in SQLite: they survive restarts and updates."""
import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL DEFAULT '',
    quality TEXT NOT NULL,
    again INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',  -- queued, downloading, done, error, cancelled
    error TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    file TEXT NOT NULL DEFAULT '',
    library TEXT NOT NULL DEFAULT '',       -- whether Jellyfin knows: pending, sent, or nothing without Jellyfin
    tries INTEGER NOT NULL DEFAULT 0,       -- times it went back to the queue because of the connection
    rejected INTEGER NOT NULL DEFAULT 0,    -- whether it was already tried again after an error 403
    picture TEXT NOT NULL DEFAULT '',       -- what was really downloaded: 1080p VP9
    copies TEXT NOT NULL DEFAULT '',        -- other files of the same video, as JSON
    queued_at INTEGER NOT NULL,             -- nanoseconds: the order of the queue
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs (status, queued_at);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
ADDED = {  # after version 1.3
    "library": "TEXT NOT NULL DEFAULT ''", "tries": "INTEGER NOT NULL DEFAULT 0", "rejected": "INTEGER NOT NULL DEFAULT 0",
    "picture": "TEXT NOT NULL DEFAULT ''", "copies": "TEXT NOT NULL DEFAULT ''",
}
# Failed, and nothing newer about the same video.
FAILED = """status = 'error'
    AND NOT EXISTS (SELECT 1 FROM jobs AS newer WHERE newer.video_id = jobs.video_id AND newer.id > jobs.id)
    AND video_id NOT IN (SELECT video_id FROM jobs WHERE status IN ('queued', 'downloading'))"""


class Store:
    def __init__(self, path: Path | None):
        """Without a path, the jobs are kept in memory."""
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(SCHEMA)
        there = {row["name"] for row in self._db.execute("PRAGMA table_info(jobs)")}
        for name, kind in ADDED.items():
            if name not in there:
                self._db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {kind}")
        # A write that changes nothing: it fails here, and not later, if the file cannot be written.
        self._db.execute("BEGIN IMMEDIATE")
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        self._db.execute(f"PRAGMA user_version = {version}")
        self._db.execute("COMMIT")

    def _all(self, sql, *args):
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args).fetchall()]

    def _run(self, sql, *args):
        with self._lock:
            return self._db.execute(sql, args)

    def add(self, items: list[dict]) -> list[int]:
        with self._lock:
            self._db.execute("BEGIN")
            try:
                ids = [
                    self._db.execute(
                        "INSERT INTO jobs (video_id, title, channel, quality, again, queued_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (i["id"], i.get("title", ""), i.get("channel", ""), i["quality"], int(i.get("again", False)), time.time_ns() + n),
                    ).lastrowid
                    for n, i in enumerate(items)
                ]
                self._db.execute("COMMIT")
                return ids
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def get(self, job: int) -> dict | None:
        return next(iter(self._all("SELECT * FROM jobs WHERE id = ?", job)), None)

    def update(self, job: int, **values) -> None:
        fields = ", ".join(f"{name} = ?" for name in values)
        self._run(f"UPDATE jobs SET {fields} WHERE id = ?", *values.values(), job)

    def next(self) -> dict | None:
        return next(iter(self.queued(1)), None)

    def queued(self, limit: int = -1) -> list[dict]:
        return self._all("SELECT * FROM jobs WHERE status = 'queued' ORDER BY queued_at, id LIMIT ?", limit)

    def count_queued(self) -> int:
        return self._all("SELECT COUNT(*) AS n FROM jobs WHERE status = 'queued'")[0]["n"]

    def recent(self, limit: int) -> list[dict]:
        return self._all(
            "SELECT * FROM jobs WHERE finished_at IS NOT NULL ORDER BY finished_at DESC, id DESC LIMIT ?", limit)

    def waiting(self) -> set[str]:
        return {row["video_id"] for row in self._all("SELECT video_id FROM jobs WHERE status IN ('queued', 'downloading')")}

    def library_pending(self) -> bool:
        return bool(self._all("SELECT 1 FROM jobs WHERE library = 'pending' LIMIT 1"))

    def library_sent(self) -> None:
        self._run("UPDATE jobs SET library = 'sent' WHERE library = 'pending'")

    def count_failed(self) -> int:
        return self._all(f"SELECT COUNT(*) AS n FROM jobs WHERE {FAILED}")[0]["n"]

    def retry_failed(self) -> int:
        """In the order in which they were added."""
        return self._run(
            "UPDATE jobs SET status = 'queued', error = '', detail = '', finished_at = NULL, tries = 0, rejected = 0, "
            f"queued_at = ? + id WHERE {FAILED}", time.time_ns()).rowcount

    def forget_copies(self, video: str) -> None:
        self._run("UPDATE jobs SET copies = '' WHERE video_id = ?", video)

    def load(self, name: str):
        rows = self._all("SELECT value FROM state WHERE name = ?", name)
        return json.loads(rows[0]["value"]) if rows else None

    def save(self, name: str, value) -> None:
        self._run("INSERT OR REPLACE INTO state VALUES (?, ?)", name, json.dumps(value))

    def requeue_unfinished(self) -> None:
        # They keep their queued_at, so they go back in front of those that were waiting.
        self._run("UPDATE jobs SET status = 'queued' WHERE status = 'downloading'")

    def cancel_queued(self) -> list[int]:
        with self._lock:
            rows = self._db.execute(
                "UPDATE jobs SET status = 'cancelled', finished_at = ? WHERE status = 'queued' RETURNING id", (time.time(),)
            ).fetchall()
        return [row["id"] for row in rows]
