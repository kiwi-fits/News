import os
import math
import time
from ffmpeg_utils import get_video_encode_args
import shutil
import tempfile
import subprocess
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from config import OUTPUT_DIR, BG_AUDIO_PATH, VIDEO_WIDTH, VIDEO_HEIGHT

ENGLISH_FONT_PATHS = [
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
]

# International Broadcast Category Themes (Midnight Navy + Electric Cyan / Cobalt / Emerald / Crimson)
WORLD_CATEGORY_THEMES = {
    "breaking":    {"badge": "BREAKING WORLD",   "bg": (220, 38, 38),   "accent": (248, 113, 113)},
    "world":       {"badge": "GLOBAL AFFAIRS",   "bg": (2, 132, 199),   "accent": (56, 189, 248)},
    "geopolitics": {"badge": "GEOPOLITICS",      "bg": (79, 70, 229),   "accent": (129, 140, 248)},
    "economy":     {"badge": "GLOBAL MARKETS",   "bg": (5, 150, 105),   "accent": (52, 211, 153)},
    "tech":        {"badge": "TECH & AI",        "bg": (8, 145, 178),   "accent": (34, 211, 238)},
    "science":     {"badge": "SCIENCE & SPACE",  "bg": (124, 58, 237),  "accent": (167, 139, 250)},
    "europe":      {"badge": "EUROPE & UK",      "bg": (37, 99, 235),   "accent": (96, 165, 250)},
    "global":      {"badge": "WORLD DESK",       "bg": (13, 148, 136),  "accent": (45, 212, 191)},
}


@lru_cache(maxsize=32)
def get_international_font(size):
    for fp in ENGLISH_FONT_PATHS:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def wrap_text(text, font, max_width, draw):
    words = text.split()
    lines = []
    curr = ""
    for w in words:
        test = f"{curr} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            curr = test
        else:
            if curr:
                lines.append(curr)
            curr = w
    if curr:
        lines.append(curr)
    return lines


def create_world_overlay_card(headline, category="world", source_name="World Desk", width=VIDEO_WIDTH, height=VIDEO_HEIGHT):
    """
    Creates an International Broadcast 1080x1920 PNG overlay:
    - Deep Midnight Navy scrims (4, 11, 24)
    - Top network bug: 'WORLD NEWS • GLOBAL DESK' + category pill
    - Lower-third international broadcast accent bar (Electric Cyan / category accent)
    - Bold English headline with clean sans-serif typography
    - Sleek cyan 'Follow World News' CTA pill & bottom ticker
    """
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    theme = WORLD_CATEGORY_THEMES.get(str(category or "world").lower(), WORLD_CATEGORY_THEMES["world"])
    badge_label = theme["badge"]
    badge_bg = theme["bg"]
    accent = theme["accent"]

    # 1. Top Midnight Navy Scrim (Y: 0 to 340)
    for y in range(0, 340):
        ratio = 1.0 - (y / 340.0)
        alpha = int(225 * (ratio ** 1.25))
        draw.line([(0, y), (width, y)], fill=(4, 11, 24, alpha))

    # 2. Lower Midnight Navy Scrim (Feathered cosine ease from Y=900 to 1080)
    fade_start = 900
    fade_peak = 1080
    for y in range(fade_start, fade_peak):
        progress = (y - fade_start) / (fade_peak - fade_start)
        alpha = int(248 * (0.5 * (1 - math.cos(progress * math.pi))))
        draw.line([(0, y), (width, y)], fill=(4, 11, 24, alpha))
    draw.rectangle([0, fade_peak, width, height], fill=(4, 11, 24, 248))

    # 3. Top-Left Network Bug: [ WORLD NEWS ] + Category Badge (Y = 148)
    bug_font = get_international_font(size=24)
    bug_text = "WORLD NEWS"
    bug_bbox = draw.textbbox((0, 0), bug_text, font=bug_font)
    bug_w = bug_bbox[2] - bug_bbox[0]
    bug_h = bug_bbox[3] - bug_bbox[1]

    bx, by = 56, 148
    pad_x, pad_y = 16, 10
    pill_h = bug_h + (pad_y * 2)

    # Network Bug Pill (Cobalt/Midnight Glass)
    draw.rounded_rectangle(
        [bx, by, bx + bug_w + (pad_x * 2) + 22, by + pill_h],
        radius=8,
        fill=(10, 24, 48, 235),
        outline=(0, 212, 255, 210),
        width=2
    )
    # Glowing Cyan live dot
    dot_x = bx + pad_x + 5
    dot_y = by + (pill_h // 2)
    draw.ellipse([dot_x - 5, dot_y - 5, dot_x + 5, dot_y + 5], fill=(0, 212, 255, 255))
    draw.text((dot_x + 12, by + pad_y - 2), bug_text, font=bug_font, fill=(255, 255, 255, 255))

    # Category Badge right next to Network Bug
    cat_x = bx + bug_w + (pad_x * 2) + 34
    cat_bbox = draw.textbbox((0, 0), badge_label, font=bug_font)
    cat_w = cat_bbox[2] - cat_bbox[0]
    draw.rounded_rectangle(
        [cat_x, by, cat_x + cat_w + (pad_x * 2), by + pill_h],
        radius=8,
        fill=(*badge_bg, 240)
    )
    draw.text((cat_x + pad_x, by + pad_y - 2), badge_label, font=bug_font, fill=(255, 255, 255, 255))

    # 4. Top-Right Desk Tag
    desk_font = get_international_font(size=20)
    desk_label = "GLOBAL DESK"
    desk_bbox = draw.textbbox((0, 0), desk_label, font=desk_font)
    desk_w = desk_bbox[2] - desk_bbox[0]
    draw.text((width - 56 - desk_w, by + 10), desk_label, font=desk_font, fill=(148, 197, 255, 210))

    # 5. Lower-Third Broadcast Accent Rule (Y = 1092)
    draw.rectangle([56, 1092, 190, 1096], fill=(*accent, 255))
    draw.rectangle([196, 1093, width - 56, 1095], fill=(255, 255, 255, 45))

    # 6. Bold International Headline (Y = 1116, max width = 820px to clear right Reels UI)
    head_font = get_international_font(size=50)
    lines = wrap_text(headline, head_font, max_width=810, draw=draw)[:3]

    hy = 1116
    line_height = 66
    for line in lines:
        draw.text((58, hy + 2), line, font=head_font, fill=(0, 0, 0, 210))
        draw.text((56, hy), line, font=head_font, fill=(248, 250, 252, 255))
        hy += line_height

    # 7. Electric Cyan "Follow World News" CTA Pill
    cta_y = hy + 22
    cta_font = get_international_font(size=24)
    cta_text = "Follow World News"
    cta_bbox = draw.textbbox((0, 0), cta_text, font=cta_font)
    cta_w = cta_bbox[2] - cta_bbox[0]
    cta_h = cta_bbox[3] - cta_bbox[1]
    cta_pad_x, cta_pad_y = 20, 10
    total_cta_w = cta_w + (cta_pad_x * 2) + 24

    draw.rounded_rectangle(
        [56, cta_y, 56 + total_cta_w, cta_y + cta_h + (cta_pad_y * 2)],
        radius=20,
        fill=(0, 212, 255, 240)
    )
    plus_cx = 56 + cta_pad_x + 7
    plus_cy = cta_y + cta_pad_y + (cta_h // 2)
    draw.line([(plus_cx - 6, plus_cy), (plus_cx + 6, plus_cy)], fill=(4, 11, 24, 255), width=3)
    draw.line([(plus_cx, plus_cy - 6), (plus_cx, plus_cy + 6)], fill=(4, 11, 24, 255), width=3)
    draw.text((plus_cx + 16, cta_y + cta_pad_y - 2), cta_text, font=cta_font, fill=(4, 11, 24, 255))

    # 8. International Ticker Footer (Y = 1705)
    footer_font = get_international_font(size=21)
    clean_src = (source_name or "International Desk").strip()
    footer_text = f"WORLD NEWS  •  {clean_src.upper()}  •  GLOBAL BRIEFING"
    draw.text((56, 1705), footer_text, font=footer_font, fill=(148, 185, 225, 200))

    overlay_path = os.path.join(OUTPUT_DIR, f"world_overlay_{int(time.time())}.png")
    overlay.save(overlay_path, "PNG")
    return overlay_path


def create_world_subtitle_track(words, width=VIDEO_WIDTH, height=VIDEO_HEIGHT, total_duration=30.0):
    """
    Creates progressive 2-line English broadcast subtitles:
    - Midnight Navy glass capsule with Electric Cyan border
    - Active spoken word highlighted in Electric Cyan (#38E8FF)
    - Max 2 lines per capsule, auto-clears cleanly between pages
    """
    if not words:
        return None, [], None

    valid_words = []
    for w in words:
        txt = (w.get("text") or "").strip()
        st = float(w.get("start", 0.0))
        et = float(w.get("end", st + 0.2))
        if txt:
            valid_words.append({"text": txt, "start": max(0.0, st), "end": max(st + 0.08, et)})

    if not valid_words:
        return None, [], None

    valid_words.sort(key=lambda x: x["start"])

    font = get_international_font(size=36)
    dummy_img = Image.new("RGBA", (1, 1))
    dummy_draw = ImageDraw.Draw(dummy_img)

    max_text_width = width - 240
    line_h = 52
    pad_x = 26
    pad_y = 14
    pill_x = 56
    pill_y = 1410

    pages = []
    cur_l1, cur_l2 = [], []
    for w in valid_words:
        txt = w["text"]
        if not cur_l2:
            test_l1 = " ".join([x["text"] for x in cur_l1] + [txt])
            bbox1 = dummy_draw.textbbox((0, 0), test_l1, font=font)
            if (bbox1[2] - bbox1[0]) <= max_text_width:
                cur_l1.append(w)
                continue
        test_l2 = " ".join([x["text"] for x in cur_l2] + [txt])
        bbox2 = dummy_draw.textbbox((0, 0), test_l2, font=font)
        if (bbox2[2] - bbox2[0]) <= max_text_width:
            cur_l2.append(w)
        else:
            pages.append({"line1": cur_l1, "line2": cur_l2})
            cur_l1 = [w]
            cur_l2 = []

    if cur_l1 or cur_l2:
        pages.append({"line1": cur_l1, "line2": cur_l2})

    tmp_dir = tempfile.mkdtemp(prefix="world_sub_frames_")
    created_files = []

    blank_frame = os.path.join(tmp_dir, "blank.png")
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(blank_frame, "PNG")
    created_files.append(blank_frame)

    playlist_entries = []
    prev_time = 0.0

    for p_idx, page in enumerate(pages):
        page_words = page["line1"] + page["line2"]
        if not page_words:
            continue

        p_start = page_words[0]["start"]
        if p_start > prev_time + 0.04:
            playlist_entries.append((blank_frame, round(p_start - prev_time, 3)))
            prev_time = p_start

        l1_str = " ".join([x["text"] for x in page["line1"]])
        l2_str = " ".join([x["text"] for x in page["line2"]])
        l1_b = dummy_draw.textbbox((0, 0), l1_str, font=font)
        l1_w = l1_b[2] - l1_b[0]
        l2_w = (dummy_draw.textbbox((0, 0), l2_str, font=font)[2] - dummy_draw.textbbox((0, 0), l2_str, font=font)[0]) if page["line2"] else 0

        page_content_w = max(l1_w, l2_w)
        pill_w = max(360, min(max_text_width + (pad_x * 2), page_content_w + (pad_x * 2)))
        pill_h = (line_h * 2 + pad_y * 2) if page["line2"] else (line_h + pad_y * 2)

        for k in range(len(page_words)):
            w_curr = page_words[k]
            step_start = max(prev_time, w_curr["start"])

            if k < len(page_words) - 1:
                step_end = max(step_start + 0.08, page_words[k + 1]["start"])
            else:
                if p_idx < len(pages) - 1:
                    next_page_start = pages[p_idx + 1]["line1"][0]["start"]
                    step_end = min(max(step_start + 0.25, w_curr["end"] + 0.15), next_page_start)
                else:
                    step_end = max(step_start + 0.3, w_curr["end"] + 0.4)

            step_dur = max(0.06, round(step_end - step_start, 3))

            frame_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(frame_img)

            # Frosted Midnight Navy capsule with Electric Cyan accent border
            draw.rounded_rectangle(
                [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                radius=12,
                fill=(6, 15, 34, 238),
                outline=(0, 212, 255, 220),
                width=2
            )

            visible_l1 = [w for w in page["line1"] if page_words.index(w) <= k]
            tx = pill_x + pad_x
            ty = pill_y + pad_y - 2
            for w in visible_l1:
                is_active = (w == w_curr)
                w_color = (56, 232, 255, 255) if is_active else (248, 250, 252, 255)
                for ox, oy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:
                    draw.text((tx + ox, ty + oy), w["text"], font=font, fill=(0, 0, 0, 235))
                draw.text((tx, ty), w["text"], font=font, fill=w_color)
                w_bbox = draw.textbbox((0, 0), w["text"] + " ", font=font)
                tx += (w_bbox[2] - w_bbox[0])

            visible_l2 = [w for w in page["line2"] if page_words.index(w) <= k]
            if visible_l2:
                tx = pill_x + pad_x
                ty = pill_y + pad_y + line_h - 2
                for w in visible_l2:
                    is_active = (w == w_curr)
                    w_color = (56, 232, 255, 255) if is_active else (248, 250, 252, 255)
                    for ox, oy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:
                        draw.text((tx + ox, ty + oy), w["text"], font=font, fill=(0, 0, 0, 235))
                    draw.text((tx, ty), w["text"], font=font, fill=w_color)
                    w_bbox = draw.textbbox((0, 0), w["text"] + " ", font=font)
                    tx += (w_bbox[2] - w_bbox[0])

            frame_file = os.path.join(tmp_dir, f"frame_{p_idx:02d}_{k:03d}.png")
            frame_img.save(frame_file, "PNG")
            created_files.append(frame_file)

            playlist_entries.append((frame_file, step_dur))
            prev_time = step_end

    if not playlist_entries:
        return None, created_files, tmp_dir

    if prev_time < total_duration:
        playlist_entries.append((blank_frame, round(total_duration - prev_time, 3)))

    playlist_path = os.path.join(tmp_dir, "sub_playlist.txt")
    with open(playlist_path, "w", encoding="utf-8") as f:
        for fpath, dur in playlist_entries:
            f.write(f"file '{fpath}'\n")
            f.write(f"duration {dur}\n")
        f.write(f"file '{playlist_entries[-1][0]}'\n")

    created_files.append(playlist_path)
    return playlist_path, created_files, tmp_dir


def compose_world_news_reel(visual_path, voice_audio_path, voice_duration, headline, category="world", source_name="World Desk", subtitles=None):
    """
    Composes a 9:16 International Broadcast World News Reel using FFmpeg:
    - Midnight Navy & Electric Cyan visual branding
    - Supports single image, multi-image Ken Burns slideshow, or news video clip
    - Word-synced English broadcast subtitles
    - Sidechain-ducked background music
    """
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_video = os.path.join(OUTPUT_DIR, f"world_reel_{int(time.time())}.mp4")

    total_duration = max(8.0, voice_duration + 1.5)
    overlay_png = create_world_overlay_card(headline, category=category, source_name=source_name)
    files_to_clean = [overlay_png]

    sub_playlist, sub_files, sub_tmp_dir = None, [], None
    if subtitles:
        sub_playlist, sub_files, sub_tmp_dir = create_world_subtitle_track(
            words=subtitles,
            width=VIDEO_WIDTH,
            height=VIDEO_HEIGHT,
            total_duration=total_duration
        )

    fps = 25
    total_frames = int(total_duration * fps)

    is_multi_image = isinstance(visual_path, (list, tuple)) and len(visual_path) > 1
    single_path = visual_path[0] if (isinstance(visual_path, (list, tuple)) and visual_path) else visual_path
    is_video = bool(not is_multi_image and single_path and str(single_path).lower().endswith(('.mp4', '.mov', '.webm', '.mkv', '.m4v')))

    extra_inputs = ["-i", overlay_png, "-i", voice_audio_path, "-i", BG_AUDIO_PATH]
    if sub_playlist:
        extra_inputs.extend(["-f", "concat", "-safe", "0", "-i", sub_playlist])

    if is_video:
        input_args = ["-stream_loop", "-1", "-i", single_path]
        overlay_idx, voice_idx, bg_audio_idx, sub_idx = 1, 2, 3, 4
        base_v_filter = (
            f"[0:v]trim=start=0:end={total_duration},setpts=PTS-STARTPTS,split=2[vbg_raw][vfg_raw];"
            f"[vbg_raw]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5,eq=brightness=-0.34:contrast=1.08[vbg];"
            f"[vfg_raw]scale=1080:-2,crop=1080:min(ih\\,680):0:(ih-out_h)/2[vfg];"
            f"[vbg][vfg]overlay=0:435[vcomp];"
        )
        if sub_playlist:
            base_v_filter += f"[vcomp][{overlay_idx}:v]overlay=0:0[vwith_top];[vwith_top][{sub_idx}:v]overlay=0:0[vout];"
        else:
            base_v_filter += f"[vcomp][{overlay_idx}:v]overlay=0:0[vout];"

    elif is_multi_image:
        valid_images = [p for p in visual_path if p and os.path.exists(p)]
        if not valid_images:
            valid_images = [single_path] if single_path else []
        n = len(valid_images)
        slide_dur = total_duration / max(1, n)
        slide_frames = int(slide_dur * fps)

        input_args = []
        filter_parts = []
        concat_inputs = ""
        for i, img in enumerate(valid_images):
            input_args.extend(["-loop", "1", "-t", f"{slide_dur:.2f}", "-i", img])
            zoom_expr = "min(zoom+0.0008,1.08)" if i % 2 == 0 else "max(1.08-0.0008*on,1.0)"
            fade_str = ",fade=t=in:st=0:d=0.35" if i > 0 else ""
            filter_parts.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"zoompan=z='{zoom_expr}':d={slide_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps}{fade_str}[v{i}];"
            )
            concat_inputs += f"[v{i}]"
        filter_parts.append(f"{concat_inputs}concat=n={n}:v=1:a=0[vslides];")
        overlay_idx, voice_idx, bg_audio_idx, sub_idx = n, n + 1, n + 2, n + 3
        if sub_playlist:
            filter_parts.append(f"[vslides][{overlay_idx}:v]overlay=0:0[vwith_top];[vwith_top][{sub_idx}:v]overlay=0:0[vout];")
        else:
            filter_parts.append(f"[vslides][{overlay_idx}:v]overlay=0:0[vout];")
        base_v_filter = "".join(filter_parts)

    else:
        input_args = ["-loop", "1", "-i", single_path]
        overlay_idx, voice_idx, bg_audio_idx, sub_idx = 1, 2, 3, 4
        base_v_filter = (
            f"[0:v]loop=loop=-1:size=1:start=0,"
            f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"zoompan=z='min(zoom+0.0008,1.10)':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps}[vzoomed];"
        )
        if sub_playlist:
            base_v_filter += f"[vzoomed][{overlay_idx}:v]overlay=0:0[vwith_top];[vwith_top][{sub_idx}:v]overlay=0:0[vout];"
        else:
            base_v_filter += f"[vzoomed][{overlay_idx}:v]overlay=0:0[vout];"

    audio_filter = (
        f"[{voice_idx}:a]volume=1.0,asplit=2[avoice1][avoice2];"
        f"[{bg_audio_idx}:a]volume=0.11,afade=t=out:st={total_duration - 2.0}:d=2.0[abg];"
        f"[abg][avoice1]sidechaincompress=threshold=0.035:ratio=4.5:attack=60:release=350[ducked_bg];"
        f"[avoice2][ducked_bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
    )

    cmd = [
        ffmpeg, "-y", "-threads", "0",
        *input_args, *extra_inputs,
        "-filter_complex", base_v_filter + audio_filter,
        "-map", "[vout]", "-map", "[aout]",
        *get_video_encode_args(),
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-t", str(total_duration), "-movflags", "+faststart",
        out_video
    ]

    try:
        num_sub_words = len(subtitles) if subtitles else 0
        print(f"🌍 Rendering 9:16 International World News Reel ({total_duration:.1f}s, {num_sub_words} word-synced subtitles)...")
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        for f in files_to_clean:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass
        if sub_tmp_dir and os.path.exists(sub_tmp_dir):
            shutil.rmtree(sub_tmp_dir, ignore_errors=True)
        print(f"🎉 International World News Reel rendered: {out_video}")
        return out_video
    except subprocess.CalledProcessError as e:
        print(f"FFmpeg World News error: {e.stderr}")
        for f in files_to_clean:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass
        if sub_tmp_dir and os.path.exists(sub_tmp_dir):
            shutil.rmtree(sub_tmp_dir, ignore_errors=True)
        return None
