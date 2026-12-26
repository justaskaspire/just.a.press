import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path

from app.media import (
    available_video_encoders,
    build_compress_command,
    can_tonemap,
    make_thumbnail,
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
        encoders = await available_video_encoders()
        self.assertIn("libx264", encoders)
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

    async def test_480p_caps_long_dimension_for_landscape_and_portrait(self):
        cases = (
            ("landscape", "1280x720", (854, 480)),
            ("portrait", "720x1280", (480, 854)),
        )
        for name, source_size, expected in cases:
            with self.subTest(orientation=name):
                source = self.root / f"{name}.mp4"
                target = self.root / f"{name}-480p.mp4"
                process = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc=size={source_size}:rate=10",
                    "-t", "0.5", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                    str(source),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr = await process.communicate()
                if process.returncode:
                    self.fail(stderr.decode("utf-8", "replace"))

                info = await inspect_media(source)
                command = build_compress_command(
                    source, target, {"resolution": "480p", "crf": 30}
                )
                await run_ffmpeg(command, info["duration"])
                output = await inspect_media(target)
                self.assertEqual((output["width"], output["height"]), expected)

    async def test_odd_size_and_incompatible_audio_copy(self):
        source = self.root / "odd.mkv"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=321x241:rate=10",
            "-f", "lavfi", "-i", "sine", "-t", "0.5",
            "-c:v", "ffv1", "-c:a", "pcm_mulaw", str(source),
        )
        self.assertEqual(await process.wait(), 0)
        info = await inspect_media(source)
        target = self.root / "odd-out.mp4"
        command = build_compress_command(source, target, {"audio_mode": "copy"}, info)
        await run_ffmpeg(command, info["duration"])
        output = await inspect_media(target)
        self.assertEqual((output["width"], output["height"]), (320, 240))
        self.assertEqual(output["audio_codecs"], ["aac"])

    async def test_hdr_is_converted_and_thumbnail_is_made(self):
        if not await can_tonemap():
            self.skipTest("FFmpeg has no zscale filter")
        source = self.root / "hdr.mkv"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10", "-t", "0.5",
            "-vf", "format=yuv420p10le,"
            "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc",
            "-c:v", "ffv1", str(source),
        )
        self.assertEqual(await process.wait(), 0)
        info = await inspect_media(source)
        self.assertEqual(info["color_transfer"], "smpte2084")
        info["tonemap"] = True
        target = self.root / "sdr.mp4"
        await run_ffmpeg(build_compress_command(source, target, {}, info), info["duration"])
        self.assertEqual((await inspect_media(target))["color_transfer"], "bt709")
        thumb = await make_thumbnail(target, self.root / "thumb.jpg", 0.5)
        self.assertGreater(thumb.stat().st_size, 0)

    async def test_original_crf_is_read_only_when_present(self):
        for encoder in ("libx264", "libx265"):
            if encoder not in await available_video_encoders():
                continue
            target = self.root / f"{encoder}.mp4"
            process = await asyncio.create_subprocess_exec(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(self.source), "-c:v", encoder, "-crf", "23", str(target),
                stderr=asyncio.subprocess.DEVNULL,
            )
            self.assertEqual(await process.wait(), 0)
            self.assertEqual((await inspect_media(target))["crf"], 23)
        other = self.root / "mpeg4.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(self.source), "-c:v", "mpeg4", str(other),
        )
        self.assertEqual(await process.wait(), 0)
        self.assertIsNone((await inspect_media(other))["crf"])

    async def test_pre_cancelled_screenshot_job_starts_no_ffmpeg_process(self):
        event = asyncio.Event()
        event.set()
        with self.assertRaises(asyncio.CancelledError):
            await extract_screenshots(
                self.source,
                self.root / "cancelled-frames",
                1.5,
                3,
                cancel_event=event,
            )


if __name__ == "__main__":
    unittest.main()
