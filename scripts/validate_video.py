#!/usr/bin/env python3
"""Validate final vertical video output with ffprobe before publishing."""
import argparse
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def probe_video(path: str) -> dict:
    target = Path(path)
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError(f"Video file is missing or empty: {path}")
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(target)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        return json.loads(result.stdout)
    except FileNotFoundError as exc:
        raise ValueError("ffprobe is not installed or not available on PATH") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()[:500]
        raise ValueError(f"ffprobe could not read the output: {detail}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("ffprobe timed out while reading the output") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("ffprobe returned invalid JSON") from exc


def validate_video(path: str) -> dict:
    data = probe_video(path)
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise ValueError("Output has no video stream")
    if video.get("width") != 1080 or video.get("height") != 1920:
        raise ValueError(f"Expected 1080x1920, got {video.get('width')}x{video.get('height')}")
    codec = (video.get("codec_name") or "").lower()
    if codec not in {"h264", "hevc"}:
        raise ValueError(f"Expected H.264 or HEVC video, got {codec or 'unknown'}")
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    try:
        fps = Fraction(rate)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Invalid frame rate reported by ffprobe: {rate}") from exc
    if fps != 30:
        raise ValueError(f"Expected 30 FPS, got {float(fps):g}")
    if audio is None:
        raise ValueError("Output has no audio stream")
    try:
        duration = float((data.get("format") or {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    if not duration or duration <= 0:
        raise ValueError("Output has invalid or zero duration")
    return {"path": path, "width": 1080, "height": 1920, "fps": 30, "video_codec": codec, "audio_codec": audio.get("codec_name", "unknown"), "duration_seconds": round(duration, 3), "size_bytes": Path(path).stat().st_size}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", default="output/final.mp4")
    args = parser.parse_args()
    try:
        report = validate_video(args.file)
    except ValueError as exc:
        print(f"VIDEO QUALITY CHECK FAILED: {exc}", file=sys.stderr)
        return 1
    print("VIDEO QUALITY CHECK PASSED")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
