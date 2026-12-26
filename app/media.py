import asyncio
import json
import logging
import math
import random
import re
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

RESOLUTION_CAPS = {
    "original": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}
VIDEO_ENCODERS = {"h264": "libx264", "h265": "libx265", "vp9": "libvpx-vp9", "av1": "libaom-av1"}
AUDIO_BITRATES = {"64k", "96k", "128k", "160k", "192k", "256k", "320k"}
# Audio codecs that can be copied into an MP4 file.
MP4_AUDIO_CODECS = {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac"}
# Transfer functions that mark a video as HDR (PQ and HLG).
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"}


async def terminate_process(process, timeout: float = 5):
    if process.returncode is not None:
        return
    try:
        process.terminate()
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        await process.wait()


async def _run(command: list[str], cancel_event: asyncio.Event | None = None):
    """Run a process to completion, stopping it on cancellation or interruption."""
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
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
                raise asyncio.CancelledError
        stdout, stderr = await communicate
    except BaseException:
        await terminate_process(process, timeout=3)
        communicate.cancel()
        await asyncio.gather(communicate, return_exceptions=True)
        raise
    finally:
        if cancel_wait:
            cancel_wait.cancel()
    return process.returncode, stdout, stderr.decode("utf-8", "replace")


def _error_detail(stderr: str, limit: int = 300) -> str:
    """The first FFmpeg lines name the cause; later ones only repeat the fallout."""
    lines = []
    for line in stderr.splitlines():
        line = re.sub(r" @ 0x[0-9a-f]+", "", line).strip()
        if line and line not in lines:
            lines.append(line)
    return " | ".join(lines[:4])[:limit]


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


async def _probe(path: Path, cancel_event: asyncio.Event | None = None):
    try:
        code, stdout, stderr = await asyncio.wait_for(
            _run([
                "ffprobe", "-v", "error", "-show_format", "-show_streams",
                "-of", "json", str(path),
            ], cancel_event),
            timeout=60,
        )
    except asyncio.TimeoutError:
        raise RuntimeError("Media inspection timed out.") from None
    if code:
        raise RuntimeError(f"FFprobe could not read this media file. {_error_detail(stderr)}")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        raise RuntimeError("FFprobe returned invalid media information.") from None
    streams = data.get("streams", [])
    # Cover art is reported as a video stream but holds a single still picture.
    video = next((
        s for s in streams
        if s.get("codec_type") == "video"
        and not s.get("disposition", {}).get("attached_pic")
    ), None)
    if not video:
        raise RuntimeError("No video stream was found.")
    return data.get("format", {}), video, streams


async def _frame_span(
    path: Path, stream_index: int, cancel_event: asyncio.Event | None = None
) -> tuple[float, float] | None:
    """Return (last frame time, video end time) by reading packets, without decoding."""
    try:
        code, stdout, stderr = await asyncio.wait_for(
            _run([
                "ffprobe", "-v", "error", "-select_streams", str(stream_index),
                "-show_entries", "packet=pts_time,dts_time,duration_time",
                "-of", "compact=p=0", str(path),
            ], cancel_event),
            timeout=600,
        )
    except asyncio.TimeoutError:
        raise RuntimeError("Reading the video frames timed out.") from None
    if code:
        raise RuntimeError(f"FFprobe could not read the video frames. {_error_detail(stderr)}")
    last = end = None
    for line in stdout.decode("utf-8", "replace").splitlines():
        fields = dict(item.split("=", 1) for item in line.split("|") if "=" in item)
        time = _number(fields.get("pts_time"))
        if time is None:
            time = _number(fields.get("dts_time"))
        if time is None:
            continue
        frame_end = time + (_number(fields.get("duration_time")) or 0)
        last = time if last is None else max(last, time)
        end = frame_end if end is None else max(end, frame_end)
    return None if last is None else (last, end)


def read_crf(path: Path) -> float | None:
    """CRF that x264 or x265 wrote inside the video. Most cameras and apps write none."""
    # The encoder writes its settings next to the first frame, near the file start.
    with path.open("rb") as file:
        head = file.read(16 * 1024 * 1024)
    match = re.search(
        rb"(?:x264 - core|x265 \(build)[^\x00]{0,4000}? crf=(\d{1,2}(?:\.\d+)?) ", head
    )
    return float(match.group(1)) if match else None


async def inspect_media(path: Path) -> dict:
    container, video, streams = await _probe(path)
    duration = _number(container.get("duration")) or _number(video.get("duration"))
    if not duration or duration <= 0:
        # Some recordings (for example browser WebM) carry no duration metadata.
        span = await _frame_span(path, video["index"])
        duration = span[1] - (_number(container.get("start_time")) or 0) if span else 0
    if duration <= 0:
        raise RuntimeError("Video duration is unavailable.")
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    # Phones store portrait video sideways with a rotation flag. Report what is seen.
    rotation = next((
        _number(item.get("rotation")) for item in video.get("side_data_list", [])
        if "rotation" in item
    ), None) or 0
    shown_width, shown_height = (height, width) if abs(rotation) % 180 == 90 else (width, height)
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "display_width": shown_width,
        "display_height": shown_height,
        "codec": video.get("codec_name", "unknown"),
        "fps": video.get("avg_frame_rate", "unknown"),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "audio_codecs": [
            s.get("codec_name", "unknown") for s in streams if s.get("codec_type") == "audio"
        ],
        "color_transfer": video.get("color_transfer", ""),
        "size": path.stat().st_size,
        "crf": read_crf(path) if video.get("codec_name") in {"h264", "hevc"} else None,
    }


def validate_settings(settings: dict) -> dict:
    normalized = {
        "crf": int(settings.get("crf", 26)),
        "preset": settings.get("preset", "medium"),
        "audio_bitrate": settings.get("audio_bitrate", "64k"),
        "video_codec": settings.get("video_codec", "h265"),
        "audio_mode": settings.get("audio_mode", "aac"),
        "resolution": settings.get("resolution", "480p"),
        "fps": settings.get("fps", "24"),
    }
    if not 20 <= normalized["crf"] <= 34:
        raise ValueError("CRF must be between 20 and 34.")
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
    command.extend(["-c:v", encoder])
    if cfg["video_codec"] in {"h264", "h265"}:
        command.extend(["-preset", cfg["preset"], "-crf", str(cfg["crf"])])
    elif cfg["video_codec"] == "vp9":
        speed = {"ultrafast": 8, "superfast": 7, "veryfast": 6, "faster": 5,
                 "fast": 4, "medium": 2, "slow": 1}[cfg["preset"]]
        command.extend(["-deadline", "good", "-cpu-used", str(speed),
                        "-crf", str(cfg["crf"]), "-b:v", "0"])
    else:
        speed = {"ultrafast": 8, "superfast": 7, "veryfast": 6, "faster": 5,
                 "fast": 4, "medium": 2, "slow": 1}[cfg["preset"]]
        command.extend(["-cpu-used", str(speed), "-crf", str(cfg["crf"]), "-b:v", "0"])
    filters = []
    cap = RESOLUTION_CAPS[cfg["resolution"]]
    if cap:
        # The selected resolution is the target for the longer image dimension:
        # landscape videos are capped by height, portrait videos by width.
        # The min() guards prevent upscaling smaller source videos.
        # When the source already fits inside the cap, round both dimensions
        # down to even values. Using -2 for the derived side can round an odd
        # source dimension up (for example 321x241 becomes 322x240).
        filters.append(
            f"scale=w='if(gte(iw,ih),"
            f"if(lte(ih,{cap}),trunc(iw/2)*2,-2),"
            f"if(lte(iw,{cap}),trunc(iw/2)*2,min(iw,{cap})))':"
            f"h='if(gte(iw,ih),"
            f"if(lte(ih,{cap}),trunc(ih/2)*2,min(ih,{cap})),"
            f"if(lte(iw,{cap}),trunc(ih/2)*2,-2))':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2"
        )
    else:
        # yuv420p needs an even width and height.
        filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
    transfer = (info or {}).get("color_transfer")
    if transfer in HDR_TRANSFERS and (info or {}).get("tonemap"):
        # Convert HDR to standard colors, otherwise the picture looks washed out.
        filters.extend([
            f"zscale=tin={transfer}:min=bt2020nc:pin=bt2020:t=linear:npl=100",
            "format=gbrpf32le",
            "zscale=p=bt709",
            "tonemap=tonemap=hable:desat=0",
            "zscale=t=bt709:m=bt709:r=tv",
        ])
    if cfg["fps"] != "original":
        filters.append(f"fps={cfg['fps']}")
    command.extend(["-vf", ",".join(filters)])
    command.extend(["-pix_fmt", "yuv420p"])
    audio_mode = cfg["audio_mode"]
    if audio_mode == "copy" and set((info or {}).get("audio_codecs", [])) - MP4_AUDIO_CODECS:
        audio_mode = "aac"
    if audio_mode == "aac":
        command.extend(["-c:a", "aac", "-b:a", cfg["audio_bitrate"]])
    elif audio_mode == "copy":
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
                    if progress_callback:
                        await progress_callback(percent)
                except ValueError:
                    continue
        code = await process.wait()
        stderr = await stderr_task
        if code:
            detail = stderr.decode("utf-8", "replace")[-1200:]
            raise RuntimeError(f"FFmpeg failed: {detail or code}")
    except BaseException:
        await terminate_process(process)
        if not stderr_task.done():
            stderr_task.cancel()
        await asyncio.gather(stderr_task, return_exceptions=True)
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


def build_screenshot_command(
    source: Path,
    target: Path,
    stream_index: int,
    timestamp: float,
    image_quality: int = 3,
    window: float | None = None,
) -> list[str]:
    """Grab the first frame at `timestamp`, or with `window`, the last frame inside it."""
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-ss", f"{timestamp:.6f}",
    ]
    if window is not None:
        command.extend(["-t", f"{window:.6f}"])
    command.extend(["-i", str(source), "-map", f"0:{stream_index}", "-an", "-sn", "-dn"])
    if window is None:
        command.extend(["-frames:v", "1"])
    if target.suffix == ".jpg":
        # MJPEG rejects limited-range and high bit depth input, so convert explicitly.
        command.extend([
            "-vf", "scale=out_range=pc,format=yuvj420p",
            "-c:v", "mjpeg", "-q:v", str(image_quality),
        ])
    else:
        command.extend(["-vf", "format=rgb24", "-c:v", "png"])
    command.extend(["-f", "image2", "-update", "1", str(target)])
    return command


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
    if cancel_event and cancel_event.is_set():
        raise asyncio.CancelledError

    container, video, _ = await _probe(source, cancel_event)
    codec = video.get("codec_name", "unknown")
    if not video.get("width") or not video.get("height") or not video.get("pix_fmt"):
        raise RuntimeError(
            f"The video stream (codec: {codec}) has no readable dimensions or pixel format. "
            "It may be damaged or use an unsupported codec."
        )
    span = await _frame_span(source, video["index"], cancel_event)
    if not span:
        raise RuntimeError("The video stream contains no frames.")
    start = _number(container.get("start_time")) or 0
    last_frame, video_end = span[0] - start, span[1] - start
    # Sample the picture track: audio can run on long after the last frame.
    sample_duration = duration
    if mode != "custom" and video_end > 0:
        sample_duration = min(duration, video_end)
    # Seeking past the last frame yields nothing, so stop just short of it.
    latest = max(0.0, last_frame - 0.001)

    output_dir.mkdir(parents=True, exist_ok=True)
    times = screenshot_times(sample_duration, count, mode, custom_timestamps)
    paths = []
    for index, timestamp in enumerate(times, 1):
        if cancel_event and cancel_event.is_set():
            raise asyncio.CancelledError
        target = output_dir / f"frame_{index:03d}.{image_format}"
        target.unlink(missing_ok=True)
        seek = min(timestamp, latest)
        # If nothing decodes there (damaged or cut-off file), use the last good frame before it.
        for backoff in (None, 2.0, 30.0):
            begin = seek if backoff is None else max(0.0, seek - backoff)
            window = None if backoff is None else seek - begin + 0.001
            code, _, stderr = await _run(build_screenshot_command(
                source, target, video["index"], begin, image_quality, window
            ), cancel_event)
            written = target.is_file() and target.stat().st_size > 0
            if written:
                break
            logger.warning(
                "No frame for screenshot %d at %.3fs (exit %s): %s", index, begin, code, stderr
            )
        if not written:
            detail = _error_detail(stderr) or "FFmpeg decoded no frame and reported no error."
            raise RuntimeError(
                f"Screenshot {index} of {len(times)} at {timestamp:.2f}s failed "
                f"(codec {codec}, {video['width']}x{video['height']}, {video['pix_fmt']}). {detail}"
            )
        if min_free_disk_bytes and shutil.disk_usage(output_dir).free < min_free_disk_bytes:
            raise RuntimeError("Screenshot extraction stopped to protect free disk space.")
        paths.append(target)
    if not paths:
        raise RuntimeError("FFmpeg produced no screenshots.")
    return paths


async def can_tonemap() -> bool:
    """True when this FFmpeg build has the filters needed for HDR conversion."""
    code, stdout, _ = await _run(["ffmpeg", "-hide_banner", "-filters"])
    names = {
        parts[1] for line in stdout.decode("utf-8", "replace").splitlines()
        if len(parts := line.split()) > 1
    }
    return code == 0 and {"zscale", "tonemap"} <= names


async def make_thumbnail(source: Path, target: Path, duration: float) -> Path | None:
    """Small JPEG preview for Telegram. A missing preview must not fail the job."""
    code, _, stderr = await _run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-ss", f"{min(1.0, duration / 2):.3f}", "-i", str(source), "-frames:v", "1",
        "-vf", "scale=320:320:force_original_aspect_ratio=decrease,format=yuvj420p",
        "-q:v", "5", str(target),
    ])
    if code or not target.is_file():
        logger.warning("Could not create a thumbnail: %s", _error_detail(stderr))
        return None
    return target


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
