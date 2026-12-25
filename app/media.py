import asyncio
import json
from pathlib import Path


async def inspect_media(path: Path) -> dict:
    process = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_format", "-show_streams",
        "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode:
        raise RuntimeError("FFprobe could not read this media file.")
    data = json.loads(stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video:
        raise RuntimeError("No video stream was found.")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "codec": video.get("codec_name", "unknown"),
        "fps": video.get("avg_frame_rate", "unknown"),
        "size": path.stat().st_size,
    }


def build_compress_command(source: Path, target: Path, settings: dict) -> list[str]:
    crf = int(settings.get("crf", 28))
    if not 18 <= crf <= 40:
        raise ValueError("CRF must be between 18 and 40.")
    preset = settings.get("preset", "veryfast")
    allowed = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium"}
    if preset not in allowed:
        raise ValueError("Unsupported encoding preset.")
    audio_bitrate = settings.get("audio_bitrate", "128k")
    if audio_bitrate not in {"64k", "96k", "128k", "160k", "192k", "256k", "320k"}:
        raise ValueError("Unsupported audio bitrate.")
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a?",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", audio_bitrate,
        "-movflags", "+faststart", "-progress", "pipe:1",
        "-nostats", str(target),
    ]


async def run_ffmpeg(command: list[str], duration: float, progress_callback=None):
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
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
                    pass
        stderr = await process.stderr.read()
        code = await process.wait()
        if code:
            detail = stderr.decode("utf-8", "replace")[-1200:]
            raise RuntimeError(f"FFmpeg failed: {detail or code}")
    except asyncio.CancelledError:
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
        raise


def screenshot_times(duration: float, count: int) -> list[float]:
    if duration <= 0:
        raise ValueError("Video duration is unavailable.")
    if not 1 <= count <= 100:
        raise ValueError("Screenshot count must be between 1 and 100.")
    if count == 1:
        return [duration / 2]
    margin = min(0.5, duration / (count * 4))
    start, end = margin, max(margin, duration - margin)
    return [start + (end - start) * i / (count - 1) for i in range(count)]


async def extract_screenshots(source: Path, output_dir: Path, duration: float, count: int):
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, timestamp in enumerate(screenshot_times(duration, count), 1):
        target = output_dir / f"frame_{index:03d}.jpg"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{timestamp:.3f}", "-i", str(source), "-frames:v", "1",
            "-q:v", "3", str(target),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        if process.returncode:
            raise RuntimeError(stderr.decode("utf-8", "replace")[-500:])
        paths.append(target)
    return paths
