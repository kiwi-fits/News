"""Lightweight 16:9 (1920x1080) long-form video composer for YouTube & Facebook."""

import os
import shutil
import subprocess
import tempfile
import time
from config import OUTPUT_DIR
from ffmpeg_utils import get_video_encode_args


def _create_16_9_subtitle_playlist(words: list[dict], total_duration: float):
    """Build a 1920x1080 transparent CC subtitle concat playlist for long-form videos."""
    if not words:
        return None, None
    valid = []
    for w in words:
        txt = (w.get("text") or "").strip()
        st = max(0.0, float(w.get("start", 0.0)))
        et = max(st + 0.08, float(w.get("end", st + 0.2)))
        if txt:
            valid.append({"text": txt, "start": st, "end": et})
    if not valid:
        return None, None
    valid.sort(key=lambda x: x["start"])

    from PIL import Image, ImageDraw
    font = _load_thumb_font(40)
    dummy = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    max_w = 1360
    pages, cur_line = [], []
    for w in valid:
        test = " ".join([x["text"] for x in cur_line] + [w["text"]])
        if dummy.textbbox((0, 0), test, font=font)[2] <= max_w and len(cur_line) < 9:
            cur_line.append(w)
        else:
            if cur_line:
                pages.append(cur_line)
            cur_line = [w]
    if cur_line:
        pages.append(cur_line)

    tmp_dir = tempfile.mkdtemp(prefix="lf_subs_")
    blank = os.path.join(tmp_dir, "blank.png")
    Image.new("RGBA", (1920, 1080), (0, 0, 0, 0)).save(blank, "PNG")
    entries, prev_end = [], 0.0

    for idx, p_words in enumerate(pages):
        line_str = " ".join(w["text"] for w in p_words)
        bb = dummy.textbbox((0, 0), line_str, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        pw, ph = tw + 60, th + 30
        px, py = (1920 - pw) // 2, 930
        for k, cw in enumerate(p_words):
            st = cw["start"]
            if st > prev_end + 0.01:
                entries.append((blank, st - prev_end))
            nt = p_words[k + 1]["start"] if k + 1 < len(p_words) else cw["end"]
            dur = max(0.05, nt - st)
            prev_end = st + dur

            img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([px, py, px + pw, py + ph], radius=18, fill=(16, 10, 26, 215), outline=(255, 215, 100, 220), width=2)
            tx, ty = px + 30, py + 12
            for j, w in enumerate(p_words):
                color = (255, 222, 85, 255) if j == k else (255, 255, 255, 255)
                draw.text((tx, ty), w["text"], font=font, fill=color)
                tx += dummy.textbbox((0, 0), w["text"] + " ", font=font)[2]
            fp = os.path.join(tmp_dir, f"sub_{idx}_{k}.png")
            img.save(fp, "PNG")
            entries.append((fp, dur))

    if prev_end < total_duration:
        entries.append((blank, total_duration - prev_end))

    playlist = os.path.join(tmp_dir, "playlist.txt")
    with open(playlist, "w", encoding="utf-8") as f:
        for path, dur in entries:
            f.write(f"file '{path}'\nduration {dur:.4f}\n")
        if entries:
            f.write(f"file '{entries[-1][0]}'\n")
    return playlist, tmp_dir


def compose_long_form_video(
    visual_paths: list[str],
    voice_audio_path: str,
    total_duration: float,
    bg_music_path: str | None = None,
    subtitles: list[dict] | None = None,
    fps: int = 25,
) -> str | None:
    """
    Render a 16:9 (1920x1080) horizontal video with Ken Burns zoom on images,
    smooth xfade transitions between segments, optional CC subtitles, and ducked BG music.
    """
    valid_visuals = [p for p in visual_paths if p and os.path.exists(p)]
    if not valid_visuals or not os.path.exists(voice_audio_path):
        return None

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_video = os.path.join(OUTPUT_DIR, f"long_form_16_9_{int(time.time() * 1000)}.mp4")
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"

    sub_playlist, sub_tmp_dir = _create_16_9_subtitle_playlist(subtitles, total_duration) if subtitles else (None, None)

    n = len(valid_visuals)
    fade_d = 0.6 if n > 1 else 0.0
    seg_dur = max(3.0, (total_duration + fade_d * max(0, n - 1)) / n)
    seg_frames = max(1, int(seg_dur * fps))
    input_args = []
    v_filters = []

    for i, path in enumerate(valid_visuals):
        is_vid = path.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".ogv"))
        if is_vid:
            input_args.extend(["-stream_loop", "-1", "-t", f"{seg_dur:.2f}", "-i", path])
            v_filters.append(
                f"[{i}:v]scale=1920:1080:force_original_aspect_ratio=increase,"
                f"crop=1920:1080,fps={fps},setsar=1[v{i}];"
            )
        else:
            input_args.extend(["-loop", "1", "-t", f"{seg_dur:.2f}", "-i", path])
            zoom_expr = "min(zoom+0.0003,1.06)" if i % 2 == 0 else "max(1.06-0.0003*on,1.0)"
            v_filters.append(
                f"[{i}:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
                f"zoompan=z='{zoom_expr}':d={seg_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps={fps},setsar=1[v{i}];"
            )

    if n == 1:
        v_cur = "[v0]"
    else:
        xfade_parts = []
        v_cur = "[v0]"
        for i in range(1, n):
            offset = max(0.5, i * (seg_dur - fade_d))
            out_lbl = "[vbase]" if i == n - 1 else f"[vx{i}]"
            xfade_parts.append(f"{v_cur}[v{i}]xfade=transition=fade:duration={fade_d:.2f}:offset={offset:.2f}{out_lbl};")
            v_cur = out_lbl
        v_filters.extend(xfade_parts)

    voice_idx = n
    input_args.extend(["-i", voice_audio_path])
    next_idx = n + 1

    bg_idx = sub_idx = None
    if bg_music_path and os.path.exists(bg_music_path):
        bg_idx = next_idx
        next_idx += 1
        input_args.extend(["-stream_loop", "-1", "-i", bg_music_path])
    if sub_playlist:
        sub_idx = next_idx
        input_args.extend(["-f", "concat", "-safe", "0", "-i", sub_playlist])

    if sub_idx is not None:
        v_filters.append(f"{v_cur}[{sub_idx}:v]overlay=0:0[vout];")
    else:
        v_filters.append(f"{v_cur}null[vout];")
    v_filter = "".join(v_filters)

    if bg_idx is not None:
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
        print(f"🎬 Rendering 16:9 Long-Form Video ({total_duration:.1f}s, {n} segments, xfade={fade_d}s)...")
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        if os.path.exists(out_video) and os.path.getsize(out_video) > 20_000:
            print(f"🎉 16:9 Long-Form Video rendered: {out_video}")
            return out_video
    except subprocess.CalledProcessError as e:
        print(f"FFmpeg 16:9 render error: {e.stderr[-500:] if e.stderr else e}")
    finally:
        if sub_tmp_dir and os.path.exists(sub_tmp_dir):
            shutil.rmtree(sub_tmp_dir, ignore_errors=True)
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
