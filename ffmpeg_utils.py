"""Shared FFmpeg encoding utilities for fast, lightweight video rendering."""

from functools import lru_cache
import shutil
import subprocess
import sys


@lru_cache(maxsize=1)
def get_video_encode_args() -> list[str]:
    """Return hardware-accelerated VideoToolbox args on macOS when available, else libx264."""
    if sys.platform == "darwin":
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        try:
            res = subprocess.run(
                [ffmpeg, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if "h264_videotoolbox" in res.stdout:
                return ["-c:v", "h264_videotoolbox", "-q:v", "65"]
        except Exception:
            pass
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
