"""Shared FFmpeg encoding utilities for fast, lightweight video rendering."""

from functools import lru_cache
import shutil
import subprocess
import sys


@lru_cache(maxsize=1)
def get_video_encode_args() -> list[str]:
    """Return hardware-accelerated VideoToolbox args on macOS when usable, else libx264."""
    if sys.platform == "darwin":
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        try:
            res = subprocess.run(
                [
                    ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.1",
                    "-c:v", "h264_videotoolbox", "-q:v", "65", "-f", "null", "-",
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0:
                return ["-c:v", "h264_videotoolbox", "-q:v", "65"]
        except Exception:
            pass
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
