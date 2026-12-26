import tempfile
import unittest
from pathlib import Path

from app.database import Database, DEFAULT_SETTINGS


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "jobs.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def add(self, job_id, settings=None):
        self.db.add_job(
            job_id, 123, 456, int(job_id[-2:], 16), "compress",
            settings or DEFAULT_SETTINGS,
        )

    def test_waiting_queue_has_no_configured_count_limit(self):
        for index in range(250):
            self.add(f"job-{index:02x}")
        running, waiting = self.db.queue_counts(123)
        self.assertEqual(running, 0)
        self.assertEqual(waiting, 250)

    def test_fifo_claim_and_state_transition(self):
        self.add("job-01")
        self.add("job-02")
        first = self.db.claim_next_job()
        second = self.db.claim_next_job()
        self.assertEqual(first["job_id"], "job-01")
        self.assertEqual(second["job_id"], "job-02")
        self.assertEqual(first["status"], "running")
        self.db.finish_job("job-01", "completed")
        self.assertEqual(self.db.get_job("job-01", 123)["status"], "completed")

    def test_waiting_job_cancellation(self):
        self.add("job-01")
        self.assertTrue(self.db.cancel_waiting("job-01", 123))
        self.assertFalse(self.db.cancel_waiting("job-01", 123))
        self.assertEqual(self.db.get_job("job-01", 123)["status"], "cancelled")

    def test_cannot_cancel_another_owner_job(self):
        self.add("job-01")
        self.assertFalse(self.db.cancel_waiting("job-01", 999))
        self.assertIsNone(self.db.get_job("job-01", 999))

    def test_recover_marks_running_jobs_interrupted(self):
        self.add("job-01")
        self.db.claim_next_job()
        self.db.recover()
        row = self.db.get_job("job-01", 123)
        self.assertEqual(row["status"], "interrupted")
        self.assertEqual(row["stage"], "interrupted")

    def test_prune_history_keeps_recent_terminal_rows_only(self):
        for index in range(105):
            self.add(f"job-{index:02x}")
            self.db.claim_next_job()
            self.db.finish_job(f"job-{index:02x}", "completed")
        self.db.prune_history(keep=100)
        with self.db._connect() as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='completed'"
            ).fetchone()[0]
        self.assertEqual(total, 100)

    def test_recent_jobs_returns_newest_terminal_jobs_only(self):
        self.add("job-01")
        self.db.claim_next_job()
        self.db.finish_job("job-01", "completed")
        self.add("job-02")
        self.assertEqual(self.db.list_recent_jobs(123)[0]["job_id"], "job-01")
        self.assertEqual(len(self.db.list_recent_jobs(123)), 1)
        self.assertEqual(self.db.list_recent_jobs(999), [])

    def test_settings_persist_and_reset(self):
        settings = self.db.get_settings(123)
        self.assertEqual(settings["crf"], 26)
        settings["crf"] = 31
        self.db.save_settings(123, settings)
        self.assertEqual(self.db.get_settings(123)["crf"], 31)
        self.db.reset_settings(123)
        self.assertEqual(self.db.get_settings(123), DEFAULT_SETTINGS)

    def test_job_settings_are_snapshotted(self):
        self.add("job-01", {"crf": 22})
        self.db.save_settings(123, {"crf": 35})
        row = self.db.claim_next_job()
        self.assertEqual(row["settings_json"], '{"crf":22}')


if __name__ == "__main__":
    unittest.main()
