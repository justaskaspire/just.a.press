import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._init()

    def _connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init(self):
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'compress',
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    error TEXT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    owner_id INTEGER PRIMARY KEY,
                    data TEXT NOT NULL
                )
            """)

    def add_job(self, job_id: str, owner_id: int, chat_id: int, message_id: int, kind: str):
        with self._connect() as db:
            db.execute(
                "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, 'queued', ?, NULL)",
                (job_id, owner_id, chat_id, message_id, kind, time.time()),
            )

    def set_status(self, job_id: str, status: str, error: str | None = None):
        with self._connect() as db:
            db.execute("UPDATE jobs SET status=?, error=? WHERE job_id=?", (status, error, job_id))

    def get_waiting(self):
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created_at"
            ).fetchall()
            return [dict(row) for row in rows]

    def list_jobs(self, owner_id: int):
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE owner_id=? AND status IN ('queued','running') ORDER BY created_at",
                (owner_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_settings(self, owner_id: int) -> dict[str, Any]:
        defaults = {"crf": 28, "preset": "veryfast", "audio_bitrate": "128k", "screenshot_count": 5}
        with self._connect() as db:
            row = db.execute("SELECT data FROM settings WHERE owner_id=?", (owner_id,)).fetchone()
        if not row:
            return defaults
        try:
            return {**defaults, **json.loads(row["data"])}
        except (TypeError, ValueError):
            return defaults

    def save_settings(self, owner_id: int, data: dict[str, Any]):
        with self._connect() as db:
            db.execute(
                "INSERT INTO settings(owner_id,data) VALUES(?,?) "
                "ON CONFLICT(owner_id) DO UPDATE SET data=excluded.data",
                (owner_id, json.dumps(data)),
            )

    def recover(self):
        with self._connect() as db:
            db.execute("UPDATE jobs SET status='interrupted' WHERE status='running'")
            db.execute("UPDATE jobs SET status='queued' WHERE status='queued'")
