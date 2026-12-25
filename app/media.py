import asyncio
import json
import math
import random
import shutil
from pathlib import Path


RESOLUTION_CAPS = {
    "original": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}
VIDEO_ENCODERS = {"h264": "libx264", "h265": "libx265"}
AUDIO_BITRATES = {"64k", "96k", "128k", "160k", "192k", "256k", "320k"}
PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium"}


async def inspect_media(path: Path) -> dict:
    process = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_format", "-show_streams",
        "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError("Media inspection timed out.") from None
    if process.returncode:
        detail = stderr.decode("utf-8", "replace")[-500:]
        raise RuntimeError(f"FFprobe could not read this media file. {detail}")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        raise RuntimeError("FFprobe returned invalid media information.") from None
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        raise RuntimeError("No video stream was found.")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError("Video duration is unavailable.")
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "codec": video.get("codec_name", "unknown"),
        "fps": video.get("avg_frame_rate", "unknown"),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "size": path.stat().st_size,
    }


def validate_settings(settings: dict) -> dict:
    normalized = {
        "crf": int(settings.get("crf", 28)),
        "preset": settings.get("preset", "veryfast"),
        "audio_bitrate": settings.get("audio_bitrate", "128k"),
        "video_codec": settings.get("video_codec", "h264"),
        "audio_mode": settings.get("audio_mode", "aac"),
        "resolution": settings.get("resolution", "original"),
        "fps": settings.get("fps", "original"),
    }
    if not 18 <= normalized["crf"] <= 40:
        raise ValueError("CRF must be between 18 and 40.")
    if normalized["preset"] not in PRESETS:
        raise ValueError("Unsupported encoding preset.")
    if normalized["audio_bitrate"] not in AUDIO_BITRATES:
        raise ValueError("Unsupported audio bitrate.")
    if normalized["video_codec"] not in VIDEO_ENCODERS:
        raise ValueError("Unsupported video codec.")
    if normalized["audio_mode"] not in {"aac", "copy", "remove"}:
        raise ValueError("Unsupported audio mode.")
    if normalized["resolution"] not in RESOLUTION_CAPS:
        raise ValueError("Unsupported resolution cap.")
    if normalized["fps"] not in {"original", "60", "30", "25", "24"}:
        raise ValueError("Unsupported frame-rate setting.")
    return normalized


def build_compress_command(source: Path, target: Path, settings: dict, info: dict | None = None) -> list[str]:
    cfg = validate_settings(settings)
    encoder = VIDEO_ENCODERS[cfg["video_codec"]]
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(source), "-map", "0:v:0",
    ]
    if cfg["audio_mode"] != "remove":
        command.extend(["-map", "0:a?"])
    command.extend(["-c:v", encoder, "-preset", cfg["preset"], "-crf", str(cfg["crf"])])
    filters = []
    cap = RESOLUTION_CAPS[cfg["resolution"]]
    if cap:
        filters.append(
            f"scale=w='if(gte(iw,ih),min(iw,{cap}),-2)':"
            f"h='if(gte(iw,ih),-2,min(ih,{cap}))':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2"
        )
    if cfg["fps"] != "original":
        filters.append(f"fps={cfg['fps']}")
    if filters:
        command.extend(["-vf", ",".join(filters)])
    command.extend(["-pix_fmt", "yuv420p"])
    if cfg["audio_mode"] == "aac":
        command.extend(["-c:a", "aac", "-b:a", cfg["audio_bitrate"]])
    elif cfg["audio_mode"] == "copy":
        command.extend(["-c:a", "copy"])
    command.extend([
        "-movflags", "+faststart", "-progress", "pipe:1", "-stats_period", "1",
        "-nostats", str(target),
    ])
    return command


async def run_ffmpeg(command: list[str], duration: float, progress_callback=None):
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stderr_task = asyncio.create_task(process.stderr.read())
    last_percent = -1
    try:
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").strip()
            if text.startswith("out_time_ms=") and duration > 0:
                try:
                    seconds = int(text.split("=", 1)[1]) / 1_000_000
                    percent = min(99, int(seconds / duration * 100))
                    if percent != last_percent and progress_callback:
                        await progress_callback(percent)
                    last_percent = percent
                except ValueError:
                    continue
        code = await process.wait()
        stderr = await stderr_task
        if code:
            detail = stderr.decode("utf-8", "replace")[-1200:]
            raise RuntimeError(f"FFmpeg failed: {detail or code}")
    except BaseException:
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        if not stderr_task.done():
            stderr_task.cancel()
        raise


def screenshot_times(
    duration: float,
    count: int,
    mode: str = "even",
    custom_timestamps: str | None = None,
) -> list[float]:
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video duration is unavailable.")
    if not 1 <= count <= 100:
        raise ValueError("Screenshot count must be between 1 and 100.")
    margin = min(0.5, duration / (count * 4))
    start, end = margin, max(margin, duration - margin)
    if mode == "custom":
        if not custom_timestamps:
            raise ValueError("Provide timestamps in seconds, for example: 10,25.")
        try:
            times = [float(item.strip()) for item in custom_timestamps.split(",") if item.strip()]
        except ValueError:
            raise ValueError("Timestamps must be seconds separated by commas.") from None
        if not times or len(times) > 100 or any(
            not math.isfinite(t) or t < 0 or t >= duration for t in times
        ):
            raise ValueError("Each timestamp must be between 0 and the video duration.")
        return sorted(set(times))
    if mode == "random":
        if count == 1:
            return [random.uniform(start, end)]
        return sorted(random.uniform(start, end) for _ in range(count))
    if mode == "beginning-middle-end":
        if count == 1:
            return [duration / 2]
        if count == 2:
            return [start, end]
        return [start + (end - start) * i / (count - 1) for i in range(count)]
    if mode != "even":
        raise ValueError("Unsupported screenshot sampling mode.")
    if count == 1:
        return [duration / 2]
    return [start + (end - start) * i / (count - 1) for i in range(count)]


async def extract_screenshots(
    source: Path,
    output_dir: Path,
    duration: float,
    count: int,
    mode: str = "even",
    custom_timestamps: str | None = None,
    image_format: str = "jpg",
    image_quality: int = 3,
    cancel_event: asyncio.Event | None = None,
    min_free_disk_bytes: int = 0,
) -> list[Path]:
    if image_format not in {"jpg", "png"}:
        raise ValueError("Screenshot format must be JPG or PNG.")
    if not 2 <= image_quality <= 31:
        raise ValueError("JPG quality must be between 2 and 31.")
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, timestamp in enumerate(
        screenshot_times(duration, count, mode, custom_timestamps), 1
    ):
        if cancel_event and cancel_event.is_set():
            raise asyncio.CancelledError
        target = output_dir / f"frame_{index:03d}.{image_format}"
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{timestamp:.6f}", "-i", str(source), "-frames:v", "1",
        ]
        if image_format == "jpg":
            command.extend(["-q:v", str(image_quality)])
        command.append(str(target))
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        communicate = asyncio.create_task(process.communicate())
        cancel_wait = asyncio.create_task(cancel_event.wait()) if cancel_event else None
        try:
            if cancel_wait:
                done, _ = await asyncio.wait(
                    {communicate, cancel_wait}, return_when=asyncio.FIRST_COMPLETED
                )
                if cancel_wait in done:
                    process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), timeout=3)
                    except asyncio.TimeoutError:
                        process.kill()
                        await process.wait()
                    communicate.cancel()
                    raise asyncio.CancelledError
            _, stderr = await communicate
        except BaseException:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=3)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
            if not communicate.done():
                communicate.cancel()
            raise
        finally:
            if cancel_wait:
                cancel_wait.cancel()
        if process.returncode:
            raise RuntimeError(stderr.decode("utf-8", "replace")[-500:])
        if min_free_disk_bytes and shutil.disk_usage(output_dir).free < min_free_disk_bytes:
            raise RuntimeError("Screenshot extraction stopped to protect free disk space.")
        paths.append(target)
    return paths


async def available_video_encoders() -> set[str]:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-encoders",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode:
        raise RuntimeError("Could not inspect FFmpeg encoders.")
    output = (stdout + stderr).decode("utf-8", "replace")
    return {name for name in VIDEO_ENCODERS.values() if name in output}
