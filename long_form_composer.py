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


def _load_thumb_font(size: int):
    from PIL import ImageFont
    for fp in (
        os.path.join(os.path.dirname(__file__), "assets", "fonts", "NotoSansTamil-Bold.ttf"),
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def create_long_form_thumbnail(visual_path: str, headline: str, badge_text: str = "") -> str | None:
    """Create a 1280x720 high-contrast YouTube thumbnail from a video or image asset."""
    if not visual_path or not os.path.exists(visual_path):
        return None
    from PIL import Image, ImageDraw
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    tmp_frame = None
    src_img_path = visual_path
    if visual_path.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".ogv")):
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        tmp_frame = os.path.join(OUTPUT_DIR, f"thumb_frame_{int(time.time() * 1000)}.jpg")
        try:
            subprocess.run(
                [ffmpeg, "-y", "-ss", "1.0", "-i", visual_path, "-vframes", "1", "-q:v", "2", tmp_frame],
                capture_output=True, text=True, check=True, timeout=15,
            )
            src_img_path = tmp_frame
        except Exception:
            return None

    try:
        with Image.open(src_img_path) as im:
            im = im.convert("RGB")
            tw, th = 1280, 720
            ratio = tw / th
            cur = im.width / max(1, im.height)
            if cur > ratio:
                nh = th
                nw = int(im.width * (th / im.height))
            else:
                nw = tw
                nh = int(im.height * (tw / im.width))
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
            left = (nw - tw) // 2
            top = (nh - th) // 2
            canvas = im.crop((left, top, left + tw, top + th)).convert("RGBA")
    except Exception:
        return None
    finally:
        if tmp_frame and os.path.exists(tmp_frame):
            try:
                os.remove(tmp_frame)
            except Exception:
                pass

    scrim = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)
    for x in range(0, 920):
        alpha = int(205 * (1.0 - x / 920.0))
        sdraw.line([(x, 0), (x, 720)], fill=(12, 8, 22, alpha))
    canvas = Image.alpha_composite(canvas, scrim)
    draw = ImageDraw.Draw(canvas)

    y_cursor = 150
    if badge_text:
        b_font = _load_thumb_font(32)
        bb = draw.textbbox((0, 0), badge_text, font=b_font)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        draw.rounded_rectangle([64, y_cursor, 64 + bw + 36, y_cursor + bh + 20], radius=14, fill=(255, 205, 55, 250))
        draw.text((82, y_cursor + 8), badge_text, font=b_font, fill=(20, 8, 12, 255))
        y_cursor += bh + 44

    h_font = _load_thumb_font(66)
    words = (headline or "").split()
    lines, cur_line = [], ""
    for w in words:
        test = f"{cur_line} {w}".strip()
        if (draw.textbbox((0, 0), test, font=h_font)[2]) <= 820:
            cur_line = test
        else:
            if cur_line:
                lines.append(cur_line)
            cur_line = w
    if cur_line:
        lines.append(cur_line)

    for line in lines[:4]:
        draw.text((68, y_cursor + 4), line, font=h_font, fill=(0, 0, 0, 230))
        draw.text((64, y_cursor), line, font=h_font, fill=(255, 255, 255, 255))
        y_cursor += 84

    out_thumb = os.path.join(OUTPUT_DIR, f"thumb_16_9_{int(time.time() * 1000)}.jpg")
    canvas.convert("RGB").save(out_thumb, "JPEG", quality=92)
    return out_thumb
