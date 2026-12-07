"""Lightweight 16:9 (1920x1080) long-form video composer for YouTube & Facebook."""

import os
import shutil
import subprocess
import time
from config import OUTPUT_DIR
from ffmpeg_utils import get_video_encode_args


def compose_long_form_video(
    visual_paths: list[str],
    voice_audio_path: str,
    total_duration: float,
    bg_music_path: str | None = None,
    fps: int = 25,
) -> str | None:
    """
    Render a 16:9 (1920x1080) horizontal video from one or more video/image assets,
    voiceover audio, and optional ducked background music.
    """
    valid_visuals = [p for p in visual_paths if p and os.path.exists(p)]
    if not valid_visuals or not os.path.exists(voice_audio_path):
        return None

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_video = os.path.join(OUTPUT_DIR, f"long_form_16_9_{int(time.time() * 1000)}.mp4")
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"

    n = len(valid_visuals)
    seg_dur = max(3.0, total_duration / n)
    input_args = []
    v_filters = []
    concat_inputs = ""

    for i, path in enumerate(valid_visuals):
        is_vid = path.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".ogv"))
        if is_vid:
            input_args.extend(["-stream_loop", "-1", "-t", f"{seg_dur:.2f}", "-i", path])
        else:
            input_args.extend(["-loop", "1", "-t", f"{seg_dur:.2f}", "-i", path])
        v_filters.append(
            f"[{i}:v]scale=1920:1080:force_original_aspect_ratio=increase,"
            f"crop=1920:1080,fps={fps},setsar=1[v{i}];"
        )
        concat_inputs += f"[v{i}]"

    v_filter = "".join(v_filters) + f"{concat_inputs}concat=n={n}:v=1:a=0[vout];"

    voice_idx = n
    input_args.extend(["-i", voice_audio_path])

    if bg_music_path and os.path.exists(bg_music_path):
        bg_idx = n + 1
        input_args.extend(["-stream_loop", "-1", "-i", bg_music_path])
        a_filter = (
            f"[{voice_idx}:a]volume=1.0,asplit=2[av1][av2];"
            f"[{bg_idx}:a]volume=0.09,afade=t=out:st={max(0.0, total_duration - 2.0):.2f}:d=2.0[abg];"
            f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=80:release=400[ducked];"
            f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
        )
    else:
        a_filter = f"[{voice_idx}:a]volume=1.0[aout]"

    cmd = [
        ffmpeg, "-y", "-threads", "0",
        *input_args,
        "-filter_complex", v_filter + a_filter,
        "-map", "[vout]", "-map", "[aout]",
        *get_video_encode_args(),
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-t", f"{total_duration:.2f}", "-movflags", "+faststart",
        out_video,
    ]

    try:
        print(f"🎬 Rendering 16:9 Long-Form Video ({total_duration:.1f}s, {n} segments)...")
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        if os.path.exists(out_video) and os.path.getsize(out_video) > 20_000:
            print(f"🎉 16:9 Long-Form Video rendered: {out_video}")
            return out_video
    except subprocess.CalledProcessError as e:
        print(f"FFmpeg 16:9 render error: {e.stderr[-500:] if e.stderr else e}")
    return None
