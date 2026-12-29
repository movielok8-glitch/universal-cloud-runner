import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from validate_video import validate_video


class VideoValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.video_path = Path(self.temp.name) / "final.mp4"
        self.video_path.write_bytes(b"video-data")
        self.payload = {
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920, "avg_frame_rate": "30/1"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"duration": "62.5"},
        }

    def tearDown(self):
        self.temp.cleanup()

    @patch("validate_video.subprocess.run")
    def test_accepts_valid_vertical_video(self, run):
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        report = validate_video(str(self.video_path))
        self.assertEqual(report["fps"], 30)
        self.assertEqual(report["video_codec"], "h264")
        self.assertEqual(report["duration_seconds"], 62.5)

    @patch("validate_video.subprocess.run")
    def test_rejects_wrong_resolution(self, run):
        self.payload["streams"][0]["width"] = 720
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "1080x1920"):
            validate_video(str(self.video_path))

    @patch("validate_video.subprocess.run")
    def test_rejects_wrong_frame_rate(self, run):
        self.payload["streams"][0]["avg_frame_rate"] = "25/1"
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "30 FPS"):
            validate_video(str(self.video_path))

    @patch("validate_video.subprocess.run")
    def test_rejects_missing_audio(self, run):
        self.payload["streams"] = self.payload["streams"][:1]
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "no audio"):
            validate_video(str(self.video_path))

    @patch("validate_video.subprocess.run")
    def test_rejects_unsupported_codec(self, run):
        self.payload["streams"][0]["codec_name"] = "vp9"
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "H.264 or HEVC"):
            validate_video(str(self.video_path))

    @patch("validate_video.subprocess.run")
    def test_rejects_zero_duration(self, run):
        self.payload["format"]["duration"] = "0"
        run.return_value = MagicMock(stdout=__import__("json").dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "duration"):
            validate_video(str(self.video_path))

    def test_rejects_missing_file_before_probing(self):
        with self.assertRaisesRegex(ValueError, "missing or empty"):
            validate_video(str(Path(self.temp.name) / "missing.mp4"))


if __name__ == "__main__":
    unittest.main()
