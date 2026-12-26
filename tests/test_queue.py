import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("API_ID", "12345")
os.environ.setdefault("API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("BOT_TOKEN", "12345:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi")
os.environ.setdefault("OWNER_ID", "12345")
os.environ.setdefault("DATA_DIR", "/tmp/just-a-press-queue-tests-data")
os.environ.setdefault("TEMP_DIR", "/tmp/just-a-press-queue-tests-tmp")

from app import config
from app.database import Database
from app.queue import JobQueue, build_caption, output_name


class DummyClient:
    pass


class RecordingQueue(JobQueue):
    def __init__(self, client, database, expected):
        super().__init__(client, database)
        self.expected = expected
        self.processed_message_ids = []
        self.all_done = asyncio.Event()

    async def _process(self, row, cancel_event):
        self.processed_message_ids.append(row["message_id"])
        self.db.finish_job(row["job_id"], "completed")
        if len(self.processed_message_ids) >= self.expected:
            self.all_done.set()


def fake_message(message_id: int):
    return SimpleNamespace(
        id=message_id,
        from_user=SimpleNamespace(id=123),
        chat=SimpleNamespace(id=456),
    )


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "queue.sqlite3")
        self.old_temp_dir = config.TEMP_DIR
        config.TEMP_DIR = self.root / "tmp"
        config.TEMP_DIR.mkdir()

    async def asyncTearDown(self):
        config.TEMP_DIR = self.old_temp_dir
        self.temp.cleanup()

    async def test_unlimited_waiting_jobs_are_persisted(self):
        queue = JobQueue(DummyClient(), self.db)
        for index in range(300):
            await queue.submit(fake_message(index))
        running, waiting = self.db.queue_counts(123)
        self.assertEqual(running, 0)
        self.assertEqual(waiting, 300)

    async def test_waiting_job_can_be_cancelled(self):
        queue = JobQueue(DummyClient(), self.db)
        job_id, _ = await queue.submit(fake_message(1))
        result = await queue.cancel(123, job_id)
        self.assertIn("cancelled", result.lower())
        self.assertEqual(self.db.get_job(job_id, 123)["status"], "cancelled")

    async def test_early_failure_is_reported(self):
        edits = []

        async def edit_text(text):
            edits.append(text)

        class Client:
            async def get_messages(self, *args):
                return SimpleNamespace(video=SimpleNamespace(file_size=10**12), document=None)

            async def send_message(self, *args):
                return SimpleNamespace(edit_text=edit_text)

        queue = JobQueue(Client(), self.db)
        await queue.submit(fake_message(1))
        await queue._process(self.db.claim_next_job(), asyncio.Event())
        self.assertIn("input limit", edits[-1])

    async def test_shutdown_marks_active_job_interrupted(self):
        class Client:
            async def get_messages(self, *args):
                raise asyncio.CancelledError

            async def send_message(self, *args):
                return None

        queue = JobQueue(Client(), self.db)
        job_id, _ = await queue.submit(fake_message(1))
        queue.stopping = True
        await queue._process(self.db.claim_next_job(), asyncio.Event())
        self.assertEqual(self.db.get_job(job_id, 123)["status"], "interrupted")

    async def test_worker_survives_a_database_error(self):
        queue = RecordingQueue(DummyClient(), self.db, 1)
        queue.retry_delay = 0
        real, calls = self.db.claim_next_job, []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk error")
            return real()

        self.db.claim_next_job = flaky
        await queue.submit(fake_message(1))
        await queue.start({"libx264"})
        await asyncio.wait_for(queue.all_done.wait(), timeout=5)
        await queue.stop()

    async def test_output_name_and_caption(self):
        self.assertEqual(output_name("My Trip.mkv"), "mytrip_just_a_press.mp4")
        self.assertEqual(output_name(None), "video_just_a_press.mp4")
        source = {
            "size": 200 * 1048576, "duration": 232, "fps": "30000/1001", "codec": "hevc",
            "display_width": 1920, "display_height": 1080, "audio_codecs": ["aac"],
        }
        result = {**source, "size": 50 * 1048576, "codec": "h264"}
        caption = build_caption(source, result, {"crf": 28, "audio_mode": "copy"}, 250)
        for text in (
            "[just.a.press](https://t.me/just_a_press_bot)", "200.0 MB → 50.0 MB", "150.0 MB (75%)", "29.97 FPS · H.265",
            "AAC (copied)", "3:52", "4m 10s",
        ):
            self.assertIn(text, caption)
        self.assertEqual(caption.count("CRF"), 1)
        with_crf = build_caption({**source, "crf": 23.0}, result, {}, 250)
        self.assertIn("Audio: AAC\nCRF 23\n", with_crf)
        self.assertLess(len(caption), 1024)

    async def test_worker_processes_jobs_in_fifo_order(self):
        expected = 20
        queue = RecordingQueue(DummyClient(), self.db, expected)
        await queue.start({"libx264"})
        for index in range(expected):
            await queue.submit(fake_message(index))
        await asyncio.wait_for(queue.all_done.wait(), timeout=5)
        await queue.stop()
        self.assertEqual(queue.processed_message_ids, list(range(expected)))
        self.assertEqual(self.db.queue_counts(123), (0, 0))


if __name__ == "__main__":
    unittest.main()
