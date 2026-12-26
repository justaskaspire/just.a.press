import json
import sqlite3
import time
from pathlib import Path
from typing import Any


DEFAULT_SETTINGS: dict[str, Any] = {
    "crf": 26,
    "preset": "medium",
    "audio_bitrate": "64k",
    "screenshot_count": 5,
    "screenshot_mode": "even",
    "screenshot_format": "jpg",
    "screenshot_quality": 3,
    "resolution": "480p",
    "fps": "24",
    "video_codec": "h265",
    "audio_mode": "aac",
    "output_mode": "video",
    "default_action": "compress",
}


class Database:
    """Small SQLite repository. Queue rows are the durable source of truth."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        return db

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
                    stage TEXT NOT NULL DEFAULT 'queued',
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    error TEXT,
                    settings_json TEXT NOT NULL DEFAULT '{}'
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            migrations = {
                "stage": "ALTER TABLE jobs ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'",
                "started_at": "ALTER TABLE jobs ADD COLUMN started_at REAL",
                "finished_at": "ALTER TABLE jobs ADD COLUMN finished_at REAL",
                "settings_json": "ALTER TABLE jobs ADD COLUMN settings_json TEXT NOT NULL DEFAULT '{}'",
            }
            for name, statement in migrations.items():
                if name not in columns:
                    db.execute(statement)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_jobs_queue
                ON jobs(status, created_at, job_id)
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    owner_id INTEGER PRIMARY KEY,
                    data TEXT NOT NULL
                )
            """)

    def add_job(self, job_id: str, owner_id: int, chat_id: int, message_id: int, kind: str, settings: dict[str, Any]):
        with self._connect() as db:
            db.execute(
                """INSERT INTO jobs
                   (job_id, owner_id, chat_id, message_id, kind, status, stage, created_at, settings_json)
                   VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?)""",
                (job_id, owner_id, chat_id, message_id, kind, time.time(),
                 json.dumps(settings, separators=(",", ":"))),
            )

    def claim_next_job(self) -> dict | None:
        """Atomically claim the oldest queued job. Only the worker calls this."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created_at, rowid LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            now = time.time()
            changed = db.execute(
                """UPDATE jobs SET status='running', stage='starting', started_at=?
                   WHERE job_id=? AND status='queued'""",
                (now, row["job_id"]),
            ).rowcount
            if not changed:
                return None
            result = dict(row)
            result.update(status="running", stage="starting", started_at=now)
            return result

    def set_stage(self, job_id: str, stage: str):
        with self._connect() as db:
            db.execute(
                "UPDATE jobs SET stage=? WHERE job_id=? AND status='running'",
                (stage, job_id),
            )

    def finish_job(self, job_id: str, status: str, error: str | None = None):
        if status not in {"completed", "failed", "cancelled", "interrupted"}:
            raise ValueError("Invalid terminal job status.")
        with self._connect() as db:
            db.execute(
                """UPDATE jobs SET status=?, stage=?, error=?, finished_at=?
                   WHERE job_id=?""",
                (status, status, error[:700] if error else None, time.time(), job_id),
            )

    def cancel_waiting(self, job_id: str, owner_id: int) -> bool:
        with self._connect() as db:
            changed = db.execute(
                """UPDATE jobs SET status='cancelled', stage='cancelled', finished_at=?
                   WHERE job_id=? AND owner_id=? AND status='queued'""",
                (time.time(), job_id, owner_id),
            ).rowcount
            return changed == 1

    def cancel_all_waiting(self, owner_id: int) -> int:
        with self._connect() as db:
            changed = db.execute(
                """UPDATE jobs SET status='cancelled', stage='cancelled', finished_at=?
                   WHERE owner_id=? AND status='queued'""",
                (time.time(), owner_id),
            )
            return changed.rowcount

    def get_job(self, job_id: str, owner_id: int) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE job_id=? AND owner_id=?",
                (job_id, owner_id),
            ).fetchone()
            return dict(row) if row else None

    def list_jobs(self, owner_id: int, limit: int = 50) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM jobs WHERE owner_id=?
                   AND status IN ('queued','running')
                   ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END,
                            created_at, rowid LIMIT ?""",
                (owner_id, max(1, min(limit, 100))),
            ).fetchall()
            return [dict(row) for row in rows]

    def list_recent_jobs(self, owner_id: int, limit: int = 10) -> list[dict]:
        """Return the newest terminal jobs for the Recent screen."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM jobs WHERE owner_id=?
                   AND status IN ('completed','failed','cancelled','interrupted')
                   ORDER BY COALESCE(finished_at, created_at) DESC, rowid DESC LIMIT ?""",
                (owner_id, max(1, min(limit, 50))),
            ).fetchall()
            return [dict(row) for row in rows]

    def queue_counts(self, owner_id: int) -> tuple[int, int]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT status, COUNT(*) AS total FROM jobs
                   WHERE owner_id=? AND status IN ('queued','running') GROUP BY status""",
                (owner_id,),
            ).fetchall()
            counts = {row["status"]: row["total"] for row in rows}
            return counts.get("running", 0), counts.get("queued", 0)

    def get_settings(self, owner_id: int) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT data FROM settings WHERE owner_id=?", (owner_id,)).fetchone()
        if not row:
            return dict(DEFAULT_SETTINGS)
        try:
            stored = json.loads(row["data"])
            if not isinstance(stored, dict):
                return dict(DEFAULT_SETTINGS)
            return {**DEFAULT_SETTINGS, **stored}
        except (TypeError, ValueError):
            return dict(DEFAULT_SETTINGS)

    def save_settings(self, owner_id: int, data: dict[str, Any]):
        with self._connect() as db:
            db.execute(
                """INSERT INTO settings(owner_id,data) VALUES(?,?)
                   ON CONFLICT(owner_id) DO UPDATE SET data=excluded.data""",
                (owner_id, json.dumps(data, separators=(",", ":"))),
            )

    def reset_settings(self, owner_id: int):
        self.save_settings(owner_id, dict(DEFAULT_SETTINGS))

    def recover(self):
        """An active job cannot safely resume without its local input file."""
        with self._connect() as db:
            db.execute(
                """UPDATE jobs SET status='interrupted', stage='interrupted',
                   error='Process restarted while this job was active.', finished_at=?
                   WHERE status='running'""",
                (time.time(),),
            )

    def prune_history(self, keep: int = 1000):
        """Bound terminal-job history without limiting the waiting queue."""
        with self._connect() as db:
            db.execute(
                """DELETE FROM jobs
                   WHERE status IN ('completed','failed','cancelled','interrupted')
                     AND job_id NOT IN (
                         SELECT job_id FROM jobs
                         WHERE status IN ('completed','failed','cancelled','interrupted')
                         ORDER BY COALESCE(finished_at, created_at) DESC
                         LIMIT ?
                     )""",
                (max(100, keep),),
            )
