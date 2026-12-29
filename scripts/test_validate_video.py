import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# The CI command adds this folder to sys.path via unittest discovery.
import validate_video


class VideoQualityValidatorTests(unittest.TestCase):
    def setUp(self):
        self.valid = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1080,
                    "height": 1920,
                    "codec_name": "h264",
                    "avg_frame_rate": "30/1",
                },
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"duration": "72.5"},
        }

    def run_validation(self, payload):
        with patch.object(validate_video, "probe_video", return_value=payload), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "stat") as stat:
            stat.return_value.st_size = 1024
            return validate_video.validate_video("sample.mp4")

    def test_accepts_valid_h264_video(self):
        report = self.run_validation(self.valid)
        self.assertEqual(report["video_codec"], "h264")
        self.assertEqual(report["fps"], 30)
        self.assertEqual(report["duration_seconds"], 72.5)

    def test_accepts_hevc_video(self):
        payload = {**self.valid, "streams": [
            {**self.valid["streams"][0], "codec_name": "hevc"},
            self.valid["streams"][1],
        ]}
        self.assertEqual(self.run_validation(payload)["video_codec"], "hevc")

    def test_rejects_landscape_or_wrong_resolution(self):
        payload = {**self.valid, "streams": [
            {**self.valid["streams"][0], "width": 1920, "height": 1080},
            self.valid["streams"][1],
        ]}
        with self.assertRaisesRegex(ValueError, "Expected 1080x1920"):
            self.run_validation(payload)

    def test_rejects_unsupported_codec(self):
        payload = {**self.valid, "streams": [
            {**self.valid["streams"][0], "codec_name": "vp9"},
            self.valid["streams"][1],
        ]}
        with self.assertRaisesRegex(ValueError, "H.264 or HEVC"):
            self.run_validation(payload)

    def test_rejects_non_30_fps(self):
        payload = {**self.valid, "streams": [
            {**self.valid["streams"][0], "avg_frame_rate": "25/1"},
            self.valid["streams"][1],
        ]}
        with self.assertRaisesRegex(ValueError, "Expected 30 FPS"):
            self.run_validation(payload)

    def test_rejects_missing_audio(self):
        payload = {**self.valid, "streams": [self.valid["streams"][0]]}
        with self.assertRaisesRegex(ValueError, "no audio stream"):
            self.run_validation(payload)

    def test_rejects_invalid_duration(self):
        payload = {**self.valid, "format": {"duration": "0"}}
        with self.assertRaisesRegex(ValueError, "invalid or zero duration"):
            self.run_validation(payload)


if __name__ == "__main__":
    unittest.main()
