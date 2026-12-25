import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.media import extract_screenshots, inspect_media

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def dimensions(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=width,height,pix_fmt",
        "-of", "csv=p=0", str(path),
    ], text=True)
    width, height, pix_fmt = out.strip().split(",")[:3]
    return int(width), int(height), pix_fmt


def source(size="160x120", rate=15, seconds=1.5):
    return ["-f", "lavfi", "-i", f"testsrc=size={size}:rate={rate}:duration={seconds}"]


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg is not installed")
class ScreenshotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def shots(self, video, count, **kwargs):
        info = await inspect_media(video)
        output = self.root / f"frames-{video.name}-{count}-{len(list(self.root.iterdir()))}"
        images = await extract_screenshots(video, output, info["duration"], count, **kwargs)
        self.assertTrue(all(p.is_file() and p.stat().st_size > 0 for p in images))
        return images

    async def test_every_count_on_a_short_video(self):
        video = self.root / "short.mp4"
        ffmpeg(*source(rate=10, seconds=1), "-pix_fmt", "yuv420p", video)
        for count in range(1, 101):
            with self.subTest(count=count):
                self.assertEqual(len(await self.shots(video, count)), count)

    async def test_long_video(self):
        video = self.root / "long.mp4"
        ffmpeg(*source("320x180", 5, 3600), "-pix_fmt", "yuv420p", "-preset", "ultrafast", video)
        self.assertEqual(len(await self.shots(video, 100)), 100)

    async def test_shapes_keep_their_dimensions(self):
        sizes = ["1280x720", "720x1280", "3840x2160", "161x121", "1x1", "2x2", "16x2", "2000x50", "50x2000"]
        for size in sizes:
            with self.subTest(size=size):
                video = self.root / f"{size}.mkv"
                ffmpeg(*source(size), "-pix_fmt", "yuv444p", "-c:v", "ffv1", video)
                images = await self.shots(video, 3)
                width, height, pix_fmt = dimensions(images[-1])
                self.assertEqual(f"{width}x{height}", size)
                self.assertEqual(pix_fmt, "yuvj420p")

    async def test_pixel_formats_in_jpg_and_png(self):
        for pix_fmt in ["yuv420p10le", "yuv422p", "yuv444p12le", "rgb24", "bgra", "gray", "pal8"]:
            with self.subTest(pix_fmt=pix_fmt):
                video = self.root / f"{pix_fmt}.mkv"
                ffmpeg(*source(), "-pix_fmt", pix_fmt, "-c:v", "png" if pix_fmt == "pal8" else "ffv1", video)
                self.assertEqual(dimensions((await self.shots(video, 2))[0])[2], "yuvj420p")
                png = await self.shots(video, 2, image_format="png")
                self.assertEqual(dimensions(png[0])[2], "rgb24")

    async def test_rotated_phone_video(self):
        flat, video = self.root / "flat.mp4", self.root / "rotated.mp4"
        ffmpeg(*source("320x180"), "-pix_fmt", "yuv420p", flat)
        ffmpeg("-display_rotation", "90", "-i", flat, "-c", "copy", video)
        self.assertEqual(dimensions((await self.shots(video, 1))[0])[:2], (180, 320))

    async def test_audio_longer_than_video(self):
        video = self.root / "audiolong.mp4"
        ffmpeg(*source(seconds=4), "-f", "lavfi", "-i", "sine=duration=30", "-pix_fmt", "yuv420p", video)
        self.assertEqual(len(await self.shots(video, 10)), 10)
        self.assertEqual(len(await self.shots(video, 1, mode="custom", custom_timestamps="25")), 1)

    async def test_time_inside_the_last_frame(self):
        video = self.root / "slow.mp4"
        ffmpeg(*source(rate=1, seconds=3), "-pix_fmt", "yuv420p", video)
        for mode in ["even", "random", "beginning-middle-end"]:
            self.assertEqual(len(await self.shots(video, 100, mode=mode)), 100)
        await self.shots(video, 1, mode="custom", custom_timestamps="2.99")

    async def test_missing_duration_metadata(self):
        video = self.root / "live.webm"
        with video.open("wb") as handle:
            subprocess.run([
                "ffmpeg", "-loglevel", "error", *source(), "-c:v", "libvpx", "-f", "webm", "pipe:1",
            ], stdout=handle, check=True)
        self.assertEqual(len(await self.shots(video, 5)), 5)

    async def test_cover_art_and_nonzero_start_time(self):
        cover, plain = self.root / "cover.jpg", self.root / "plain.mp4"
        ffmpeg(*source("64x64", 1, 1), "-frames:v", "1", cover)
        ffmpeg(*source(), "-pix_fmt", "yuv420p", plain)
        art = self.root / "art.mp4"
        ffmpeg("-i", cover, "-i", plain, "-map", "0", "-map", "1", "-c", "copy",
               "-disposition:v:0", "attached_pic", art)
        self.assertEqual(dimensions((await self.shots(art, 3))[0])[:2], (160, 120))
        late = self.root / "late.ts"
        ffmpeg("-i", plain, "-c", "copy", "-output_ts_offset", "100", late)
        self.assertEqual(len(await self.shots(late, 10)), 10)

    async def test_cut_off_file_uses_frames_that_exist(self):
        whole, video = self.root / "whole.mkv", self.root / "cut.mkv"
        ffmpeg(*source(seconds=10), "-pix_fmt", "yuv420p", whole)
        data = whole.read_bytes()
        video.write_bytes(data[: len(data) * 6 // 10])
        self.assertEqual(len(await self.shots(video, 10)), 10)

    async def test_undecodable_video_fails_with_a_reason(self):
        video = self.root / "broken.mp4"
        ffmpeg(*source(), "-pix_fmt", "yuv420p", video)
        # Keep the container index intact but wipe every byte of picture data.
        data = bytearray(video.read_bytes())
        start, end = data.index(b"mdat") + 4, data.index(b"moov") - 4
        data[start:end] = bytes(end - start)
        video.write_bytes(data)
        with self.assertRaisesRegex(RuntimeError, "Screenshot 1 of 3|no readable dimensions or pixel format"):
            await extract_screenshots(video, self.root / "none", 1.5, 3)

    async def test_no_frame_is_never_reported_as_success(self):
        video = self.root / "v.mp4"
        ffmpeg(*source(), "-pix_fmt", "yuv420p", video)
        from unittest.mock import patch
        import app.media as media
        real = media.build_screenshot_command
        with patch.object(media, "build_screenshot_command",
                          lambda s, t, i, ts, q=3, w=None: real(s, t, i, 999, q)):
            with self.assertRaisesRegex(RuntimeError, "Screenshot 1 of 3"):
                await extract_screenshots(video, self.root / "none", 1.5, 3)


if __name__ == "__main__":
    unittest.main()
