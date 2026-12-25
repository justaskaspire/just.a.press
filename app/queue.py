import asyncio
import shutil
import uuid
from pathlib import Path

from app import config
from app.media import inspect_media, build_compress_command, run_ffmpeg, extract_screenshots


class JobQueue:
    def __init__(self, client, database):
        self.client = client
        self.db = database
        self.waiting = asyncio.Queue()  # Intentionally unlimited.
        self.cancel_events = {}
        self.worker_task = None

    async def start(self):
        self.db.recover()
        for row in self.db.get_waiting():
            await self.waiting.put(row)
        self.worker_task = asyncio.create_task(self._worker())

    async def submit(self, message, kind="compress"):
        job_id = uuid.uuid4().hex[:8]
        row = {
            "job_id": job_id,
            "owner_id": message.from_user.id,
            "chat_id": message.chat.id,
            "message_id": message.id,
            "kind": kind,
        }
        self.db.add_job(job_id, row["owner_id"], row["chat_id"], row["message_id"], kind)
        await self.waiting.put(row)
        return job_id, self.waiting.qsize()

    async def cancel(self, job_id=None):
        if job_id:
            event = self.cancel_events.get(job_id)
            if event:
                event.set()
                return "Cancellation requested for the active job."
            for item in list(self.waiting._queue):
                if item["job_id"] == job_id:
                    self.waiting._queue.remove(item)
                    self.db.set_status(job_id, "cancelled")
                    self.waiting.task_done()
                    return "Waiting job cancelled."
            return "Job not found."
        if self.cancel_events:
            next(iter(self.cancel_events.values())).set()
            return "Cancellation requested for the active job."
        return "No active job."

    async def _worker(self):
        while True:
            row = await self.waiting.get()
            job_id = row["job_id"]
            cancel_event = asyncio.Event()
            self.cancel_events[job_id] = cancel_event
            self.db.set_status(job_id, "running")
            workdir = config.TEMP_DIR / job_id
            workdir.mkdir(parents=True, exist_ok=True)
            status = None
            try:
                message = await self.client.get_messages(row["chat_id"], row["message_id"])
                if not message or not (message.video or message.document):
                    raise RuntimeError("Original Telegram message is no longer available.")
                media = message.video or message.document
                size = int(getattr(media, "file_size", 0) or 0)
                if size and size > config.MAX_INPUT_MB * 1024 * 1024:
                    raise RuntimeError(f"File exceeds the configured {config.MAX_INPUT_MB} MB input limit.")
                source = workdir / "input_media"
                status = await self.client.send_message(row["chat_id"], f"Job {job_id}: downloading…")
                downloaded = await self.client.download_media(message, file_name=str(source))
                if not downloaded:
                    raise RuntimeError("Telegram download failed.")
                source = Path(downloaded)
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                free_bytes = shutil.disk_usage(workdir).free
                if free_bytes < source.stat().st_size + 100 * 1024 * 1024:
                    raise RuntimeError("Not enough free disk space to process this video safely.")
                info = await inspect_media(source)
                if info["duration"] > config.MAX_JOB_SECONDS:
                    raise RuntimeError("Video exceeds the configured duration limit.")
                if row["kind"] == "screenshots":
                    images = await extract_screenshots(source, workdir / "frames", info["duration"], int(self.db.get_settings(row["owner_id"]).get("screenshot_count", 5)))
                    from pyrogram.types import InputMediaPhoto
                    for offset in range(0, len(images), 10):
                        if cancel_event.is_set():
                            raise asyncio.CancelledError
                        batch = [InputMediaPhoto(str(path)) for path in images[offset:offset + 10]]
                        await self.client.send_media_group(row["chat_id"], batch)
                else:
                    target = workdir / "compressed.mp4"
                    async def progress(percent):
                        if cancel_event.is_set():
                            raise asyncio.CancelledError
                        if percent in {10, 25, 50, 75, 90}:
                            try:
                                await status.edit_text(f"Job {job_id}: compressing… {percent}%")
                            except Exception:
                                pass
                    command = build_compress_command(source, target, self.db.get_settings(row["owner_id"]))
                    encode_task = asyncio.create_task(run_ffmpeg(command, info["duration"], progress))
                    cancel_task = asyncio.create_task(cancel_event.wait())
                    done, pending = await asyncio.wait(
                        {encode_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if cancel_task in done:
                        encode_task.cancel()
                        await asyncio.gather(encode_task, return_exceptions=True)
                        raise asyncio.CancelledError
                    cancel_task.cancel()
                    await asyncio.gather(cancel_task, return_exceptions=True)
                    await encode_task
                    if not target.exists() or target.stat().st_size == 0:
                        raise RuntimeError("FFmpeg produced no output.")
                    if target.stat().st_size > 2_000 * 1024 * 1024:
                        raise RuntimeError("Output exceeds Telegram's documented MTProto transfer ceiling.")
                    await status.edit_text("Uploading compressed video…")
                    await self.client.send_video(row["chat_id"], str(target), supports_streaming=True)
                self.db.set_status(job_id, "completed")
                if status:
                    await status.edit_text(f"Job {job_id}: completed.")
            except asyncio.CancelledError:
                self.db.set_status(job_id, "cancelled")
                if status:
                    await status.edit_text(f"Job {job_id}: cancelled.")
            except Exception as exc:
                self.db.set_status(job_id, "failed", str(exc)[:500])
                if status:
                    await status.edit_text(f"Job {job_id}: failed. {str(exc)[:700]}")
            finally:
                self.cancel_events.pop(job_id, None)
                shutil.rmtree(workdir, ignore_errors=True)
                self.waiting.task_done()
