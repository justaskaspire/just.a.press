import unittest
from pathlib import Path

from app.media import build_compress_command, screenshot_times


class MediaTests(unittest.TestCase):
    def test_screenshot_count_and_spacing(self):
        times = screenshot_times(100, 5)
        self.assertEqual(len(times), 5)
        self.assertTrue(all(a < b for a, b in zip(times, times[1:])))
        self.assertGreater(times[0], 0)
        self.assertLess(times[-1], 100)

    def test_screenshot_count_bounds(self):
        with self.assertRaises(ValueError):
            screenshot_times(20, 0)
        with self.assertRaises(ValueError):
            screenshot_times(20, 101)

    def test_compress_command_uses_safe_defaults(self):
        command = build_compress_command(Path("in.mp4"), Path("out.mp4"), {})
        self.assertIn("libx264", command)
        self.assertIn("veryfast", command)
        self.assertIn("28", command)
        self.assertIn("pipe:1", command)

    def test_invalid_crf_is_rejected(self):
        with self.assertRaises(ValueError):
            build_compress_command(Path("in.mp4"), Path("out.mp4"), {"crf": 99})


if __name__ == "__main__":
    unittest.main()
