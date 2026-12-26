import unittest
from pathlib import Path

from app.media import (
    build_compress_command,
    screenshot_times,
    validate_settings,
)


class MediaTests(unittest.TestCase):
    def test_screenshot_count_and_spacing(self):
        times = screenshot_times(100, 5)
        self.assertEqual(len(times), 5)
        self.assertTrue(all(a < b for a, b in zip(times, times[1:])))
        self.assertGreater(times[0], 0)
        self.assertLess(times[-1], 100)

    def test_dense_sampling_keeps_unique_subsecond_timestamps(self):
        times = screenshot_times(0.1, 100)
        self.assertEqual(len(times), 100)
        self.assertEqual(len({round(value, 6) for value in times}), 100)

    def test_screenshot_count_bounds(self):
        with self.assertRaises(ValueError):
            screenshot_times(20, 0)
        with self.assertRaises(ValueError):
            screenshot_times(20, 101)

    def test_random_screenshot_timestamps_are_sorted_and_bounded(self):
        times = screenshot_times(60, 20, "random")
        self.assertEqual(len(times), 20)
        self.assertEqual(times, sorted(times))
        self.assertTrue(all(0 < value < 60 for value in times))

    def test_custom_screenshot_timestamps(self):
        self.assertEqual(
            screenshot_times(100, 5, "custom", "20, 10, 20, 30"),
            [10.0, 20.0, 30.0],
        )

    def test_custom_timestamps_are_validated(self):
        with self.assertRaises(ValueError):
            screenshot_times(10, 1, "custom", "10")
        with self.assertRaises(ValueError):
            screenshot_times(10, 1, "custom", "not-a-time")
        with self.assertRaises(ValueError):
            screenshot_times(10, 1, "custom", "nan")

    def test_compress_command_uses_safe_defaults(self):
        command = build_compress_command(Path("in.mp4"), Path("out.mp4"), {})
        self.assertIn("libx265", command)
        self.assertIn("medium", command)
        self.assertIn("26", command)
        self.assertIn("pipe:1", command)
        self.assertIn("+faststart", command)

    def test_resolution_and_fps_options(self):
        command = build_compress_command(
            Path("in.mp4"),
            Path("out.mp4"),
            {"resolution": "720p", "fps": "30"},
        )
        self.assertIn("-vf", command)
        self.assertTrue(any("720" in item for item in command))
        self.assertTrue(any("fps=30" in item for item in command))

    def test_portrait_and_landscape_resolution_scaling_targets_long_dimension(self):
        landscape = build_compress_command(
            Path("in.mp4"), Path("out.mp4"), {"resolution": "480p"}
        )
        portrait = build_compress_command(
            Path("in.mp4"), Path("out.mp4"), {"resolution": "480p"}
        )
        scale_filter = landscape[landscape.index("-vf") + 1]
        # Keep the long-dimension cap while rounding both dimensions down
        # when the source already fits, avoiding odd output dimensions.
        self.assertIn(
            "if(gte(iw,ih),if(lte(ih,480),trunc(iw/2)*2,-2),"
            "if(lte(iw,480),trunc(iw/2)*2,min(iw,480)))",
            scale_filter,
        )
        self.assertIn(
            "if(gte(iw,ih),if(lte(ih,480),trunc(ih/2)*2,min(ih,480)),"
            "if(lte(iw,480),trunc(ih/2)*2,-2))",
            scale_filter,
        )
        self.assertEqual(
            scale_filter,
            portrait[portrait.index("-vf") + 1],
        )

    def test_audio_copy_and_remove(self):
        copy_command = build_compress_command(
            Path("in.mp4"), Path("out.mp4"), {"audio_mode": "copy"}
        )
        self.assertIn("copy", copy_command)
        remove_command = build_compress_command(
            Path("in.mp4"), Path("out.mp4"), {"audio_mode": "remove"}
        )
        self.assertNotIn("0:a?", remove_command)

    def test_invalid_settings_are_rejected(self):
        for settings in (
            {"crf": 99},
            {"preset": "made-up"},
            {"audio_bitrate": "1k"},
            {"video_codec": "mpeg4"},
            {"resolution": "8k"},
            {"fps": "120"},
            {"audio_mode": "broken"},
        ):
            with self.subTest(settings=settings):
                with self.assertRaises(ValueError):
                    validate_settings(settings)

    def test_h265_command(self):
        command = build_compress_command(
            Path("in.mp4"), Path("out.mp4"), {"video_codec": "h265"}
        )
        self.assertIn("libx265", command)

    def test_crf_range_and_all_presets(self):
        for crf in range(20, 35):
            self.assertEqual(validate_settings({"crf": crf})["crf"], crf)
        for preset in ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"):
            self.assertEqual(validate_settings({"preset": preset})["preset"], preset)
        with self.assertRaises(ValueError):
            validate_settings({"crf": 19})
        with self.assertRaises(ValueError):
            validate_settings({"crf": 35})

    def test_vp9_and_av1_commands_use_supported_rate_control(self):
        vp9 = build_compress_command(
            Path("in.mp4"), Path("out.webm"), {"video_codec": "vp9"}
        )
        av1 = build_compress_command(
            Path("in.mp4"), Path("out.mkv"), {"video_codec": "av1"}
        )
        self.assertIn("libvpx-vp9", vp9)
        self.assertIn("-b:v", vp9)
        self.assertIn("libaom-av1", av1)
        self.assertIn("-cpu-used", av1)


if __name__ == "__main__":
    unittest.main()
