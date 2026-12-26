import asyncio
import json
import logging
import shutil
import time
import uuid
from pathlib import Path

from pyrogram.types import InputMediaDocument, InputMediaPhoto

from app import config
from app.media import (
    build_compress_command,
    can_tonemap,
    make_thumbnail,
    extract_screenshots,
    inspect_media,
    run_ffmpeg,
    HDR_TRANSFERS,
    VIDEO_ENCODERS,
)

logger = logging.getLogger(__name__)


def output_name(original: str | None) -> str:
    stem = "".join(Path(original or "").stem.lower().split())[:100]
    return f"{stem or 'video'}_just_a_press.mp4"


CODEC_NAMES = {"h264": "H.264", "hevc": "H.265", "av1": "AV1", "vp9": "VP9"}


def _codec(name: str) -> str:
    return CODEC_NAMES.get(name, name.upper())


def _megabytes(size: int) -> str:
    return f"{size / 1048576:.1f} MB"


def _clock(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _elapsed(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def _picture(info: dict) -> str:
    parts = [f"{info['display_width']}×{info['display_height']}"]
    top, _, bottom = str(info["fps"]).partition("/")
    try:
        fps = float(top) / float(bottom or 1)
        parts.append(f"{round(fps, 2):g} FPS")
    except (ValueError, ZeroDivisionError):
        pass
    parts.append(_codec(info["codec"]))
    return " · ".join(parts)


def _bitrate(info: dict) -> str:
    bits = info["size"] * 8 / info["duration"]
    return f"{bits / 1e6:.1f} Mbps" if bits >= 1e6 else f"{bits / 1000:.0f} kbps"


def _audio(info: dict) -> str:
    codecs = info["audio_codecs"]
    return _codec(codecs[0]) if codecs else "none"


def build_caption(source: dict, result: dict, settings: dict, seconds: float) -> str:
    old, new = source["size"], result["size"]
    # "Copy" falls back to AAC when the source audio does not fit into MP4.
    mode = settings.get("audio_mode", "aac")
    reencoded = mode == "aac" or result["audio_codecs"] != source["audio_codecs"]
    audio = _audio(result)
    if result["audio_codecs"]:
        audio += f" {settings.get('audio_bitrate', '128k')}" if reencoded else " (copied)"
    return "\n".join([
        "✅ Compressed by [just.a.press](https://t.me/just_a_press_bot)",
        "",
        f"📦 Size: {_megabytes(old)} → {_megabytes(new)}",
        f"📉 Saved: {_megabytes(old - new)} ({(old - new) * 100 // old}%)",
        "",
        "🎬 Original",
        _picture(source),
        f"Bitrate: {_bitrate(source)}",
        f"Audio: {_audio(source)}",
        *([f"CRF {source['crf']:g}"] if source.get("crf") is not None else []),
        "",
        "⚙️ Compressed",
        _picture(result),
        f"Bitrate: {_bitrate(result)}",
        f"Audio: {audio}",
        f"CRF {settings.get('crf', 28)} · {settings.get('preset', 'veryfast')}",
        "",
        f"⏱ Duration: {_clock(result['duration'])}",
        f"🕒 Processing time: {_elapsed(seconds)}",
    ])


class JobQueue:
    """SQLite-backed FIFO queue with unlimited waiting capacity."""

    def __init__(self, client, database):
        self.client = client
        self.db = database
        self.wake = asyncio.Event()
        self.cancel_events: dict[str, asyncio.Event] = {}
        self.worker_task: asyncio.Task | None = None
        self.stopping = False
        self.retry_delay = 5.0
        self._last_status_edit: dict[str, float] = {}
        self.available_encoders: set[str] = set()

    async def start(self, available_encoders: set[str] | None = None):
        if self.worker_task and not self.worker_task.done():
            return
        self.stopping = False
        self.available_encoders = set(available_encoders or ())
        self.db.recover()
        self.db.prune_history()
        # The temporary directory is app-owned. No job is active before the worker starts.
        for child in config.TEMP_DIR.iterdir():
            # Job work directories use 10-character lowercase hex IDs.
            # Leave unrelated files and the SQLite/session files untouched.
            if (
                child.is_dir()
                and len(child.name) == 10
                and all(char in "0123456789abcdef" for char in child.name)
            ):
                shutil.rmtree(child, ignore_errors=True)
        self.wake.set()
        self.worker_task = asyncio.create_task(self._worker(), name="just-a-press-queue")

    async def stop(self):
        self.stopping = True
        for event in self.cancel_events.values():
            event.set()
        self.wake.set()
        if self.worker_task:
            try:
                await asyncio.wait_for(self.worker_task, timeout=20)
            except asyncio.TimeoutError:
                self.worker_task.cancel()
                await asyncio.gather(self.worker_task, return_exceptions=True)

    async def submit(self, message, kind: str = "compress", overrides: dict | None = None):
        if kind not in {"compress", "screenshots"}:
            raise ValueError("Unsupported job type.")
        if not message.from_user or not message.chat:
            raise ValueError("Could not identify the source message.")
        job_id = uuid.uuid4().hex[:10]
        settings = self.db.get_settings(message.from_user.id)
        if overrides:
            settings.update(overrides)
        self.db.add_job(
            job_id,
            message.from_user.id,
            message.chat.id,
            message.id,
            kind,
            settings,
        )
        self.wake.set()
        running, waiting = self.db.queue_counts(message.from_user.id)
        return job_id, waiting + (1 if running else 0)

    async def cancel(self, owner_id: int, job_id: str | None = None) -> str:
        if job_id:
            event = self.cancel_events.get(job_id)
            row = self.db.get_job(job_id, owner_id)
            if not row:
                return "Job not found."
            if row["status"] == "running" and event:
                event.set()
                return f"Cancellation requested for job {job_id}."
            if row["status"] == "queued" and self.db.cancel_waiting(job_id, owner_id):
                return f"Waiting job {job_id} cancelled."
            return "That job is no longer waiting."
        active = [
            (jid, event) for jid, event in self.cancel_events.items()
            if (row := self.db.get_job(jid, owner_id)) and row["status"] == "running"
        ]
        if active:
            active[0][1].set()
            return f"Cancellation requested for job {active[0][0]}."
        return "No active job."

    async def clear_waiting(self, owner_id: int) -> int:
        return self.db.cancel_all_waiting(owner_id)

    async def _edit_status(self, status, text: str, job_id: str, force: bool = False):
        if not status:
            return False
        now = asyncio.get_running_loop().time()
        if not force and now - self._last_status_edit.get(job_id, 0) < 4:
            return False
        self._last_status_edit[job_id] = now
        try:
            await status.edit_text(text)
        except Exception:
            return False
        return True

    async def _download(self, message, destination: Path, status, job_id: str, cancel_event):
        last_update = 0.0

        async def progress(current, total):
            nonlocal last_update
            if cancel_event.is_set():
                self.client.stop_transmission()
                return
            now = asyncio.get_running_loop().time()
            if total and now - last_update >= 5:
                last_update = now
                percent = min(100, int(current * 100 / total))
                await self._edit_status(
                    status, f"Job {job_id}: downloading… {percent}%", job_id
                )

        return await self.client.download_media(
            message,
            file_name=str(destination),
            progress=progress,
        )

    async def _upload_video(self, chat_id, target: Path, status, job_id: str, cancel_event, settings, extra):
        last_update = 0.0

        async def progress(current, total):
            nonlocal last_update
            if cancel_event.is_set():
                self.client.stop_transmission()
                return
            now = asyncio.get_running_loop().time()
            if total and now - last_update >= 5:
                last_update = now
                percent = min(100, int(current * 100 / total))
                await self._edit_status(
                    status, f"Job {job_id}: uploading… {percent}%", job_id
                )

        if settings.get("output_mode") == "document":
            return await self.client.send_document(
                chat_id, str(target), file_name=extra["file_name"],
                thumb=extra.get("thumb"), caption=extra.get("caption", ""),
                progress=progress
            )
        return await self.client.send_video(
            chat_id, str(target), supports_streaming=True, progress=progress, **extra
        )

    async def _process(self, row: dict, cancel_event: asyncio.Event):
        job_id = row["job_id"]
        workdir = config.TEMP_DIR / job_id
        status = None
        try:
            # Sent before any check, so that every failure can be reported.
            status = await self.client.send_message(
                row["chat_id"], f"Job {job_id}: preparing download…"
            )
            workdir.mkdir(parents=True, exist_ok=True)
            message = await self.client.get_messages(row["chat_id"], row["message_id"])
            if not message or not (message.video or message.document):
                raise RuntimeError("Original Telegram message is no longer available.")
            media = message.video or message.document
            size = int(getattr(media, "file_size", 0) or 0)
            if size and size > config.MAX_INPUT_MB * 1024 * 1024:
                raise RuntimeError(
                    f"File exceeds the configured {config.MAX_INPUT_MB} MB input limit."
                )
            expected_input_bytes = size or config.MAX_INPUT_MB * 1024 * 1024
            free_before_download = shutil.disk_usage(workdir).free
            required_free = expected_input_bytes + config.MIN_FREE_DISK_MB * 1024 * 1024
            if free_before_download < required_free:
                raise RuntimeError(
                    "Not enough free disk space for this source and the required safety reserve."
                )

            self.db.set_stage(job_id, "downloading")
            try:
                downloaded = await asyncio.wait_for(
                    self._download(
                        message, workdir / "source_media", status, job_id, cancel_event
                    ),
                    timeout=config.MAX_DOWNLOAD_SECONDS,
                )
            except asyncio.TimeoutError:
                raise RuntimeError("Telegram download timed out.") from None
            if cancel_event.is_set() or not downloaded:
                raise asyncio.CancelledError
            source = Path(downloaded)
            if not source.is_file():
                raise RuntimeError("Telegram download did not produce a local file.")

            free_bytes = shutil.disk_usage(workdir).free
            if free_bytes < source.stat().st_size + config.MIN_FREE_DISK_MB * 1024 * 1024:
                raise RuntimeError(
                    f"Not enough free disk space. Keep at least {config.MIN_FREE_DISK_MB} MB free."
                )

            self.db.set_stage(job_id, "inspecting")
            await self._edit_status(status, f"Job {job_id}: inspecting video…", job_id, True)
            info = await inspect_media(source)
            if info["duration"] > config.MAX_JOB_SECONDS:
                raise RuntimeError(
                    f"Video exceeds the configured {config.MAX_JOB_SECONDS}-second limit."
                )
            if cancel_event.is_set():
                raise asyncio.CancelledError

            settings = self.db.get_settings(row["owner_id"])
            try:
                settings.update(json.loads(row.get("settings_json") or "{}"))
            except (TypeError, ValueError):
                pass
            if row["kind"] == "screenshots":
                self.db.set_stage(job_id, "extracting")
                await self._edit_status(
                    status, f"Job {job_id}: extracting screenshots…", job_id, True
                )
                try:
                    images = await asyncio.wait_for(
                        extract_screenshots(
                            source,
                            workdir / "frames",
                            info["duration"],
                            int(settings["screenshot_count"]),
                            settings["screenshot_mode"],
                            settings.get("custom_timestamps"),
                            settings["screenshot_format"],
                            int(settings.get("screenshot_quality", 3)),
                            cancel_event,
                            config.MIN_FREE_DISK_MB * 1024 * 1024,
                        ),
                        timeout=config.MAX_JOB_SECONDS,
                    )
                except asyncio.TimeoutError:
                    raise RuntimeError("Screenshot extraction timed out.") from None
                if not images:
                    raise RuntimeError("FFmpeg produced no screenshots.")
                # Telegram rejects very wide, tall or large pictures sent as photos.
                width, height = info["width"], info["height"]
                photo_shape = (
                    width + height <= 10000
                    and max(width, height) <= 20 * min(width, height)
                )

                def fits_photo(path):
                    return photo_shape and path.stat().st_size <= 9 * 1024 * 1024

                index = 0
                while index < len(images):
                    if cancel_event.is_set():
                        raise asyncio.CancelledError
                    first = images[index]
                    as_photo = fits_photo(first)
                    batch_paths = [first]
                    index += 1
                    while index < len(images) and len(batch_paths) < 10:
                        candidate = images[index]
                        if fits_photo(candidate) != as_photo:
                            break
                        batch_paths.append(candidate)
                        index += 1
                    if len(batch_paths) == 1:
                        if as_photo:
                            await self.client.send_photo(row["chat_id"], str(first))
                        else:
                            await self.client.send_document(row["chat_id"], str(first))
                    elif as_photo:
                        media_group = [InputMediaPhoto(str(path)) for path in batch_paths]
                        await self.client.send_media_group(row["chat_id"], media_group)
                    else:
                        media_group = [InputMediaDocument(str(path)) for path in batch_paths]
                        await self.client.send_media_group(row["chat_id"], media_group)
            else:
                target = workdir / "compressed.mp4"
                encoder = VIDEO_ENCODERS.get(settings.get("video_codec", "h264"))
                if not encoder or encoder not in self.available_encoders:
                    raise RuntimeError("The selected video encoder is not available on this host.")
                if info["color_transfer"] in HDR_TRANSFERS:
                    info["tonemap"] = await can_tonemap()
                command = build_compress_command(source, target, settings, info)
                self.db.set_stage(job_id, "encoding")
                await self._edit_status(
                    status, f"Job {job_id}: compressing… 0%", job_id, True
                )

                shown = 0

                async def progress(percent):
                    nonlocal shown
                    if cancel_event.is_set():
                        raise asyncio.CancelledError
                    if target.exists():
                        if target.stat().st_size > config.MAX_OUTPUT_MB * 1024 * 1024:
                            raise RuntimeError("Output reached the configured size limit.")
                        if shutil.disk_usage(workdir).free < config.MIN_FREE_DISK_MB * 1024 * 1024:
                            raise RuntimeError("Encoding stopped to protect the host's free disk space.")
                    if percent >= shown + 10 and await self._edit_status(
                        status, f"Job {job_id}: compressing… {percent}%", job_id
                    ):
                        shown = percent

                encode_task = asyncio.create_task(
                    run_ffmpeg(command, info["duration"], progress)
                )
                cancel_task = asyncio.create_task(cancel_event.wait())
                try:
                    done, _ = await asyncio.wait(
                        {encode_task, cancel_task},
                        timeout=config.MAX_JOB_SECONDS,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if not done:
                        encode_task.cancel()
                        await asyncio.gather(encode_task, return_exceptions=True)
                        raise RuntimeError("Encoding exceeded the job time limit.")
                    if cancel_task in done:
                        encode_task.cancel()
                        await asyncio.gather(encode_task, return_exceptions=True)
                        raise asyncio.CancelledError
                    await encode_task
                finally:
                    cancel_task.cancel()
                    await asyncio.gather(cancel_task, return_exceptions=True)

                if cancel_event.is_set():
                    raise asyncio.CancelledError
                if not target.is_file() or target.stat().st_size == 0:
                    raise RuntimeError("FFmpeg produced no output.")
                if target.stat().st_size > config.MAX_OUTPUT_MB * 1024 * 1024:
                    raise RuntimeError(
                        f"Output exceeds the configured {config.MAX_OUTPUT_MB} MB Telegram transfer limit."
                    )

                new_size = target.stat().st_size
                old_size = source.stat().st_size
                if new_size >= old_size:
                    self.db.finish_job(job_id, "completed")
                    await self._edit_status(
                        status,
                        f"Job {job_id}: the result was not smaller "
                        f"({new_size / 1048576:.1f} MB, original {old_size / 1048576:.1f} MB), "
                        "so I did not send it. Try a higher CRF or a lower resolution.",
                        job_id, True,
                    )
                    return

                extra = {"file_name": output_name(getattr(media, "file_name", None))}
                try:
                    result = await inspect_media(target)
                    extra.update(
                        duration=round(result["duration"]),
                        width=result["display_width"],
                        height=result["display_height"],
                        caption=build_caption(
                            info, result, settings, time.time() - row["started_at"]
                        ),
                    )
                    thumb = await make_thumbnail(
                        target, workdir / "thumb.jpg", result["duration"]
                    )
                    if thumb:
                        extra["thumb"] = str(thumb)
                except RuntimeError:
                    logger.warning("Could not read the compressed video.", exc_info=True)

                self.db.set_stage(job_id, "uploading")
                await self._edit_status(
                    status, f"Job {job_id}: uploading compressed video…", job_id, True
                )
                try:
                    uploaded = await asyncio.wait_for(
                        self._upload_video(
                            row["chat_id"], target, status, job_id, cancel_event, settings, extra
                        ),
                        timeout=config.MAX_UPLOAD_SECONDS,
                    )
                except asyncio.TimeoutError:
                    raise RuntimeError("Telegram upload timed out.") from None
                if cancel_event.is_set() or uploaded is None:
                    raise asyncio.CancelledError

            self.db.finish_job(job_id, "completed")
            await self._edit_status(status, f"Job {job_id}: completed.", job_id, True)
        except asyncio.CancelledError:
            if self.stopping:
                state, text = "interrupted", "interrupted by a restart. Please send the video again."
            else:
                state, text = "cancelled", "cancelled."
            self.db.finish_job(job_id, state)
            await self._edit_status(status, f"Job {job_id}: {text}", job_id, True)
        except Exception as exc:
            self.db.finish_job(job_id, "failed", str(exc))
            await self._edit_status(
                status, f"Job {job_id}: failed. {str(exc)[:500]}", job_id, True
            )
        finally:
            self.cancel_events.pop(job_id, None)
            self._last_status_edit.pop(job_id, None)
            shutil.rmtree(workdir, ignore_errors=True)

    async def _worker(self):
        broken = False
        while True:
            try:
                if broken:
                    # Only this worker runs jobs, so any "running" row is left over.
                    self.db.recover()
                    broken = False
                row = self.db.claim_next_job()
                if row is None:
                    if self.stopping:
                        return
                    self.wake.clear()
                    # Recheck after clearing to avoid losing a submission signal.
                    row = self.db.claim_next_job()
                    if row is None:
                        await self.wake.wait()
                        continue
                job_id = row["job_id"]
                event = asyncio.Event()
                self.cancel_events[job_id] = event
                try:
                    await self._process(row, event)
                except asyncio.CancelledError:
                    self.db.finish_job(job_id, "interrupted", "Worker stopped during shutdown.")
                    raise
                finally:
                    self.cancel_events.pop(job_id, None)
            except Exception:
                logger.exception("Queue worker error. Retrying.")
                broken = True
                if not self.stopping:
                    await asyncio.sleep(self.retry_delay)
            if self.stopping:
                return
