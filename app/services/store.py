"""The jobs, in SQLite: they survive restarts and updates."""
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
    queued_at INTEGER NOT NULL,             -- nanoseconds: the order of the queue
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs (status, queued_at);
"""


class Store:
    def __init__(self, path: Path | None):
        """Without a path, the jobs are kept in memory."""
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(SCHEMA)
        if "library" not in {row["name"] for row in self._db.execute("PRAGMA table_info(jobs)")}:  # from version 1.3
            self._db.execute("ALTER TABLE jobs ADD COLUMN library TEXT NOT NULL DEFAULT ''")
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

    def requeue_unfinished(self) -> None:
        # They keep their queued_at, so they go back in front of those that were waiting.
        self._run("UPDATE jobs SET status = 'queued' WHERE status = 'downloading'")

    def cancel_queued(self) -> list[int]:
        with self._lock:
            rows = self._db.execute(
                "UPDATE jobs SET status = 'cancelled', finished_at = ? WHERE status = 'queued' RETURNING id", (time.time(),)
            ).fetchall()
        return [row["id"] for row in rows]
