import asyncio
import json
from pathlib import Path
from app.config import get_settings


async def probe_media(path: str | Path) -> dict:
    settings = get_settings()
    process = await asyncio.create_subprocess_exec(settings.ffprobe_binary, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    stdout, stderr = await process.communicate()
    if process.returncode != 0:
        raise RuntimeError(stderr.decode("utf-8", errors="replace").strip() or "FFprobe failed")
    return json.loads(stdout)
