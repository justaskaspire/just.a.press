import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path

from app.media import (
    build_compress_command,
    extract_screenshots,
    inspect_media,
    run_ffmpeg,
)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
class FFmpegIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "sample.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15",
            "-t", "1.5", "-pix_fmt", "yuv420p", "-c:v", "libx264",
            str(self.source),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        if process.returncode:
            self.fail(stderr.decode("utf-8", "replace"))

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_probe_compress_and_extract_screenshots(self):
        info = await inspect_media(self.source)
        self.assertEqual(info["width"], 160)
        self.assertEqual(info["height"], 120)
        self.assertGreater(info["duration"], 1)

        target = self.root / "compressed.mp4"
        command = build_compress_command(self.source, target, {"crf": 30})
        await run_ffmpeg(command, info["duration"])
        self.assertTrue(target.is_file())
        self.assertGreater(target.stat().st_size, 0)

        output_dir = self.root / "frames"
        images = await extract_screenshots(
            self.source, output_dir, info["duration"], 3
        )
        self.assertEqual(len(images), 3)
        self.assertTrue(all(path.is_file() and path.stat().st_size > 0 for path in images))


if __name__ == "__main__":
    unittest.main()
