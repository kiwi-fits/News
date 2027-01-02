import os
import time
from datetime import datetime
import glob
import random
from ffmpeg_utils import get_video_encode_args
import shutil
import tempfile
import subprocess
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from config import OUTPUT_DIR, CHRISTIAN_BG_AUDIO_PATH, VIDEO_WIDTH, VIDEO_HEIGHT, BASE_DIR

SERIF_BOLD_FONTS = [
    # macOS
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
    "/System/Library/Fonts/Supplemental/Baskerville.ttc",
    "/System/Library/Fonts/Supplemental/Palatino.ttc",
    "/Library/Fonts/Georgia Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    # Linux / Ubuntu (GitHub Actions)
    "/usr/share/fonts/truetype/msttcorefonts/georgiab.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Georgia_Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSerif-Bold.otf",
]

SERIF_REGULAR_FONTS = [
    # macOS
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "/System/Library/Fonts/Supplemental/Baskerville.ttc",
    "/System/Library/Fonts/Supplemental/Palatino.ttc",
    "/Library/Fonts/Georgia.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    # Linux / Ubuntu (GitHub Actions)
    "/usr/share/fonts/truetype/msttcorefonts/georgia.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Georgia.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSerif-Regular.otf",
]

@lru_cache(maxsize=32)
def get_devotional_font(size, bold=True):
    fonts = SERIF_BOLD_FONTS if bold else SERIF_REGULAR_FONTS
    for fp in fonts:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()

def create_christian_word_subtitles(words, width=VIDEO_WIDTH, height=VIDEO_HEIGHT, total_duration=30.0):
    """
    Creates dynamic, progressive 2-line word-by-word subtitles for 'Jesus Hears You':
    - Words appear one by one.
    - Active word glows in radiant divine gold (255, 226, 88).
    - Maximum 2 lines per capsule.
    - When Line 2 is full and finished, clears completely and restarts on Line 1.
    - Deep celestial glass capsule with golden 2px border.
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

    font = get_devotional_font(34, bold=False)
    dummy_img = Image.new("RGBA", (1, 1))
    dummy_draw = ImageDraw.Draw(dummy_img)

    max_text_width = 820
    pill_w = 880
    pill_h = 140
    pill_x = (width - pill_w) // 2
    pill_y = 1260

    # 1. Group words into 2-line pages
    pages = []
    cur_l1 = []
    cur_l2 = []

    for w in valid_words:
        txt = w["text"]
        if not cur_l2:
            test_l1 = " ".join([x["text"] for x in cur_l1] + [txt])
            bbox1 = dummy_draw.textbbox((0, 0), test_l1, font=font)
            if (bbox1[2] - bbox1[0]) <= max_text_width:
                cur_l1.append(w)
                continue
        # Line 1 is full, test Line 2
        test_l2 = " ".join([x["text"] for x in cur_l2] + [txt])
        bbox2 = dummy_draw.textbbox((0, 0), test_l2, font=font)
        if (bbox2[2] - bbox2[0]) <= max_text_width:
            cur_l2.append(w)
        else:
            # Line 2 full! Finish page and restart on Line 1
            pages.append({"line1": cur_l1, "line2": cur_l2})
            cur_l1 = [w]
            cur_l2 = []

    if cur_l1 or cur_l2:
        pages.append({"line1": cur_l1, "line2": cur_l2})

    tmp_dir = tempfile.mkdtemp(prefix="christian_subs_")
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
            gap_dur = round(p_start - prev_time, 3)
            playlist_entries.append((blank_frame, gap_dur))
            prev_time = p_start

        # Calculate centered line offsets
        l1_w_list = [dummy_draw.textbbox((0, 0), x["text"] + " ", font=font)[2] - dummy_draw.textbbox((0, 0), x["text"] + " ", font=font)[0] for x in page["line1"]]
        l1_total_w = sum(l1_w_list)
        l1_start_x = (width - l1_total_w) // 2

        l2_w_list = [dummy_draw.textbbox((0, 0), x["text"] + " ", font=font)[2] - dummy_draw.textbbox((0, 0), x["text"] + " ", font=font)[0] for x in page["line2"]] if page["line2"] else []
        l2_total_w = sum(l2_w_list) if l2_w_list else 0
        l2_start_x = (width - l2_total_w) // 2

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

            # Deep Royal Purple Glass Pill with 2px Radiant Gold Border (Safe Zone Y=1260..1400)
            draw.rounded_rectangle(
                [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
                radius=20,
                fill=(26, 7, 36, 235),
                outline=(235, 195, 85, 240),
                width=2
            )

            # Safe-zone CTA pill just above the CC box, larger font
            cta_text = "Share It. Good News Arrives Soon!"
            cta_font = get_devotional_font(32, bold=True)
            cta_bbox = draw.textbbox((0, 0), cta_text, font=cta_font)
            cta_tw = cta_bbox[2] - cta_bbox[0]
            cta_th = cta_bbox[3] - cta_bbox[1]
            cta_pw = cta_tw + 56
            cta_ph = cta_th + 28
            cta_px = (width - cta_pw) // 2
            cta_py = pill_y - cta_ph - 26
            draw.rounded_rectangle(
                [cta_px, cta_py, cta_px + cta_pw, cta_py + cta_ph],
                radius=22,
                fill=(255, 205, 55, 248),
                outline=(255, 255, 255, 245),
                width=3,
            )
            draw.text(
                (cta_px + 28, cta_py + 12),
                cta_text,
                font=cta_font,
                fill=(25, 8, 12, 255),
            )

            # Draw Centered Line 1
            visible_l1 = [w for w in page["line1"] if page_words.index(w) <= k]
            is_single_line = len(page["line2"]) == 0
            tx = l1_start_x
            ty = pill_y + 49 if is_single_line else pill_y + 20
            for w in visible_l1:
                is_active = (w == w_curr)
                w_color = (255, 226, 90, 255) if is_active else (255, 255, 255, 255)
                for ox, oy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:
                    draw.text((tx + ox, ty + oy), w["text"], font=font, fill=(0, 0, 0, 240))
                draw.text((tx, ty), w["text"], font=font, fill=w_color)
                w_bbox = draw.textbbox((0, 0), w["text"] + " ", font=font)
                tx += (w_bbox[2] - w_bbox[0])

            # Draw Centered Line 2
            visible_l2 = [w for w in page["line2"] if page_words.index(w) <= k]
            if visible_l2:
                tx = l2_start_x
                ty = pill_y + 74
                for w in visible_l2:
                    is_active = (w == w_curr)
                    w_color = (255, 226, 90, 255) if is_active else (255, 255, 255, 235)
                    for ox, oy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:
                        draw.text((tx + ox, ty + oy), w["text"], font=font, fill=(0, 0, 0, 240))
                    draw.text((tx, ty), w["text"], font=font, fill=w_color)
                    w_bbox = draw.textbbox((0, 0), w["text"] + " ", font=font)
                    tx += (w_bbox[2] - w_bbox[0])

            frame_file = os.path.join(tmp_dir, f"frame_{p_idx:02d}_{k:03d}.png")
            frame_img.save(frame_file, "PNG", compress_level=1)
            created_files.append(frame_file)

            playlist_entries.append((frame_file, step_dur))
            prev_time = step_end

    if not playlist_entries:
        return None, created_files, tmp_dir

    if prev_time < total_duration:
        rem_dur = round(total_duration - prev_time, 3)
        playlist_entries.append((blank_frame, rem_dur))

    playlist_path = os.path.join(tmp_dir, "sub_playlist.txt")
    with open(playlist_path, "w", encoding="utf-8") as f:
        for fpath, dur in playlist_entries:
            f.write(f"file '{fpath}'\n")
            f.write(f"duration {dur}\n")
        last_f = playlist_entries[-1][0]
        f.write(f"file '{last_f}'\n")

    created_files.append(playlist_path)
    return playlist_path, created_files, tmp_dir

_CACHED_CHRISTMAS_FRAME = None
_CACHED_CHRISTMAS_SNOW = None
_CACHED_CHRISTMAS_BELL = None


def _draw_christmas_bell(draw, cx, cy, scale=1.0):
    """Draw a festive golden Christmas bell with a red bow."""
    s = scale
    # Bell body (trapezoid + dome)
    gold = (255, 215, 95, 235)
    gold_dark = (210, 160, 45, 240)
    bell_pts = [
        (cx - int(14 * s), cy - int(12 * s)),
        (cx + int(14 * s), cy - int(12 * s)),
        (cx + int(24 * s), cy + int(22 * s)),
        (cx - int(24 * s), cy + int(22 * s)),
    ]
    draw.polygon(bell_pts, fill=gold, outline=gold_dark)
    draw.ellipse([cx - int(14 * s), cy - int(24 * s), cx + int(14 * s), cy], fill=gold, outline=gold_dark)
    # Clapper
    draw.ellipse([cx - int(6 * s), cy + int(18 * s), cx + int(6 * s), cy + int(30 * s)], fill=gold_dark)
    # Red bow on top
    red = (215, 35, 50, 240)
    draw.polygon([(cx, cy - int(22 * s)), (cx - int(18 * s), cy - int(32 * s)), (cx - int(14 * s), cy - int(16 * s))], fill=red)
    draw.polygon([(cx, cy - int(22 * s)), (cx + int(18 * s), cy - int(32 * s)), (cx + int(14 * s), cy - int(16 * s))], fill=red)
    draw.ellipse([cx - int(5 * s), cy - int(26 * s), cx + int(5 * s), cy - int(16 * s)], fill=(245, 60, 75, 255))


def get_christmas_frame_overlay(width=VIDEO_WIDTH, height=VIDEO_HEIGHT):
    """Cached festive gold/crimson border + bells for December (no center scrim)."""
    global _CACHED_CHRISTMAS_FRAME
    out_path = os.path.join(tempfile.gettempdir(), "christmas_frame_overlay_v2.png")
    if _CACHED_CHRISTMAS_FRAME and os.path.exists(_CACHED_CHRISTMAS_FRAME):
        return _CACHED_CHRISTMAS_FRAME

    frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(frame)

    # Subtle warm crimson/gold top & bottom edge glow (keeps center 100% clear)
    for y in range(0, 90):
        alpha = int(110 * (1.0 - y / 90.0))
        draw.line([(0, y), (width, y)], fill=(120, 12, 24, alpha))
    for y in range(height - 90, height):
        alpha = int(110 * ((y - (height - 90)) / 90.0))
        draw.line([(0, y), (width, y)], fill=(120, 12, 24, alpha))

    # Thin metallic gold inner border
    draw.rectangle([(14, 14), (width - 15, height - 15)], outline=(255, 215, 110, 160), width=3)

    frame.save(out_path, "PNG")
    _CACHED_CHRISTMAS_FRAME = out_path
    return out_path


def get_christmas_bell_sprite():
    """Cached 220x220 transparent Christmas bell sprite for animated swinging."""
    global _CACHED_CHRISTMAS_BELL
    out_path = os.path.join(tempfile.gettempdir(), "christmas_bell_sprite_v2.png")
    if _CACHED_CHRISTMAS_BELL and os.path.exists(_CACHED_CHRISTMAS_BELL):
        return _CACHED_CHRISTMAS_BELL

    custom_bell = os.path.join(BASE_DIR, "assets", "christmas_bell.png")
    if os.path.exists(custom_bell):
        bell_img = Image.open(custom_bell).convert("RGBA")
        bell_img.thumbnail((220, 220), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
        canvas.paste(bell_img, ((220 - bell_img.width) // 2, (220 - bell_img.height) // 2), bell_img)
        canvas.save(out_path, "PNG")
    else:
        bell_img = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
        draw = ImageDraw.Draw(bell_img)
        _draw_christmas_bell(draw, 110, 112, scale=1.9)
        bell_img.save(out_path, "PNG")
    _CACHED_CHRISTMAS_BELL = out_path
    return out_path


def get_christmas_snow_overlay(width=VIDEO_WIDTH, height=VIDEO_HEIGHT):
    """Cached double-height transparent snow layer for smooth downward scrolling."""
    global _CACHED_CHRISTMAS_SNOW
    out_path = os.path.join(tempfile.gettempdir(), "christmas_snow_overlay.png")
    if _CACHED_CHRISTMAS_SNOW and os.path.exists(_CACHED_CHRISTMAS_SNOW):
        return _CACHED_CHRISTMAS_SNOW

    rng = random.Random(2512)
    snow = Image.new("RGBA", (width, height * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(snow)
    for _ in range(140):
        x = rng.randint(10, width - 10)
        y = rng.randint(0, height - 1)
        r = rng.randint(2, 6)
        alpha = rng.randint(130, 225)
        for offset_y in (y, y + height):
            draw.ellipse([x - r, offset_y - r, x + r, offset_y + r], fill=(255, 255, 255, alpha))
    snow.save(out_path, "PNG")
    _CACHED_CHRISTMAS_SNOW = out_path
    return out_path


def _create_christian_cta_png(out_png):
    """Creates a clean 1080x1920 transparent PNG with a warm gold closing CTA pill."""
    try:
        img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = None
        for fp in (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ):
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, 38)
                    break
                except Exception:
                    pass
        if font is None:
            font = ImageFont.load_default()
        draw.rounded_rectangle(
            [(96, VIDEO_HEIGHT - 340), (VIDEO_WIDTH - 96, VIDEO_HEIGHT - 220)],
            radius=52,
            fill=(18, 20, 32, 210),
            outline=(255, 215, 100, 235),
            width=4,
        )
        cta_text = "Type AMEN  &  Follow for Daily Peace"
        bbox = draw.textbbox((0, 0), cta_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(((VIDEO_WIDTH - tw) // 2, VIDEO_HEIGHT - 280 - th // 2), cta_text, font=font, fill=(255, 230, 145, 255))
        img.save(out_png, "PNG")
        return out_png
    except Exception:
        return None


def _build_overlay_chain(v_cur, snow_idx, xmas_idx, bell_idx, sub_idx, cta_idx=None, total_duration=15.0, fps=25):
    """Build FFmpeg filter steps for snow, Christmas frame, swinging bell, CC subtitles, closing CTA & gold progress bar."""
    parts = []
    if snow_idx is not None:
        parts.append(f"[{snow_idx}:v]crop=1080:1920:0:'1920-mod(t*140,1920)'[vsnow_crop];{v_cur}[vsnow_crop]overlay=0:0:shortest=1[vsnow];")
        v_cur = "[vsnow]"
    if xmas_idx is not None:
        parts.append(f"{v_cur}[{xmas_idx}:v]overlay=0:0[vxmas];")
        v_cur = "[vxmas]"
    if bell_idx is not None:
        parts.append(f"[{bell_idx}:v]rotate='0.22*sin(2*PI*t/1.4)':c=none:ow=220:oh=220[vbell_rot];{v_cur}[vbell_rot]overlay=W-235:18:shortest=1[vbell];")
        v_cur = "[vbell]"
    if sub_idx is not None:
        parts.append(f"{v_cur}[{sub_idx}:v]overlay=0:0[vsub];")
        v_cur = "[vsub]"
    if cta_idx is not None:
        cta_start = max(0.0, total_duration - 2.5)
        parts.append(f"{v_cur}[{cta_idx}:v]overlay=0:0:enable='gte(t,{cta_start:.2f})'[vcta];")
        v_cur = "[vcta]"
    dur_safe = max(1.0, float(total_duration))
    parts.append(
        f"color=c=#FFD255:s=1080x12:r={fps}[vpbar];"
        f"{v_cur}[vpbar]overlay=x='-W+(W*t/{dur_safe:.2f})':y=H-12:shortest=1[vout];"
    )
    return "".join(parts)


_DIVINE_LOTTIE_RULES = (
    ("1f54a", ("peace", "spirit", "rest", "calm", "dove", "gentle", "quiet")),
    ("1f64f", ("pray", "prayer", "amen", "trust", "hands", "lord", "kneel")),
    ("1f56f", ("night", "dark", "darkness", "shadow", "candle", "weary", "tears")),
    ("1f305", ("morning", "dawn", "new day", "arise", "sunrise", "awake", "tomorrow")),
    ("2764", ("love", "heart", "mercy", "compassion", "grace", "family", "heal")),
    ("1f31f", ("light", "shine", "star", "guide", "way", "path", "heaven")),
    ("1f308", ("promise", "covenant", "storm", "rain", "miracle", "hope")),
    ("2728", ("bless", "blessing", "joy", "glory", "favor", "praise")),
)


def _fetch_divine_lottie(codepoint: str, dest_dir: str):
    """Downloads & caches a free Google Noto Animated Emoji Lottie JSON (Apache 2.0)."""
    if not codepoint:
        return None
    import json as _json
    import requests as _req
    os.makedirs(dest_dir, exist_ok=True)
    cache_p = os.path.join(dest_dir, f"lottie_{codepoint}.json")
    if os.path.exists(cache_p) and os.path.getsize(cache_p) > 500:
        try:
            with open(cache_p, "r", encoding="utf-8") as f:
                data = _json.load(f)
            if isinstance(data, dict) and "layers" in data and "op" in data:
                return data
        except Exception:
            pass
    try:
        r = _req.get(f"https://fonts.gstatic.com/s/e/notoemoji/latest/{codepoint}/lottie.json", timeout=10)
        if r.status_code == 200 and len(r.content) > 500:
            data = r.json()
            if isinstance(data, dict) and "layers" in data and "op" in data:
                with open(cache_p, "w", encoding="utf-8") as f:
                    _json.dump(data, f, separators=(",", ":"))
                return data
    except Exception:
        pass
    return None


def _attach_divine_icons(scenes: list[dict], assets_dir: str):
    """Assigns a unique moving Noto Lottie devotional icon (or animated Golden Cross) per scene."""
    used = set()
    cycle = ["1f54a", "1f64f", "2728", "1f31f", "2764", "1f305", "1f56f", "1f308"]
    for idx, sc in enumerate(scenes):
        low = str(sc.get("text") or "").lower()
        chosen_cp = None
        for cp, kws in _DIVINE_LOTTIE_RULES:
            if cp not in used and any(k in low for k in kws):
                chosen_cp = cp
                break
        if not chosen_cp:
            chosen_cp = next((c for c in cycle if c not in used), None)
        if chosen_cp:
            used.add(chosen_cp)
            sc["lottieData"] = _fetch_divine_lottie(chosen_cp, assets_dir)
        else:
            sc["lottieData"] = None


def _build_divine_scenes(headline, subtitles, total_duration):
    """Groups word timings into crisp 6-12 word devotional scenes for Hyperframes."""
    import re as _re
    if subtitles and isinstance(subtitles, list):
        scenes = []
        chunk = []
        for w in subtitles:
            txt = str(w.get("text") or w.get("word") or "").strip()
            if not txt:
                continue
            chunk.append({
                "text": txt,
                "start": round(float(w.get("start", 0.0)), 3),
                "end": round(float(w.get("end", float(w.get("start", 0.0)) + 0.25)), 3),
            })
            ends_sent = txt.endswith((".", "!", "?", ";"))
            if len(chunk) >= 9 or (ends_sent and len(chunk) >= 4):
                scenes.append({
                    "text": " ".join(x["text"] for x in chunk),
                    "words": chunk,
                    "start": round(chunk[0]["start"], 2),
                    "end": round(min(total_duration - 0.2, chunk[-1]["end"] + 0.3), 2),
                })
                chunk = []
        if chunk:
            scenes.append({
                "text": " ".join(x["text"] for x in chunk),
                "words": chunk,
                "start": round(chunk[0]["start"], 2),
                "end": round(min(total_duration - 0.2, chunk[-1]["end"] + 0.35), 2),
            })
        if scenes:
            # Ensure non-overlapping boundaries
            for i in range(len(scenes) - 1):
                scenes[i]["end"] = max(scenes[i]["start"] + 0.6, min(scenes[i]["end"], scenes[i + 1]["start"]))
            return scenes

    # Fallback: split headline into 2-3 devotional phrases
    raw = [s.strip() for s in _re.split(r'(?<=[.!?])\s+', str(headline or "Jesus hears your prayer today.").strip()) if s.strip()]
    seg = max(2.0, (total_duration - 1.0) / max(1, len(raw)))
    return [{"text": s, "start": round(i * seg, 2), "end": round((i + 1) * seg, 2)} for i, s in enumerate(raw)]


def compose_christian_reel_hyperframes(visual_path, voice_audio_path, voice_duration, headline, verse_reference=None, category="promise", subtitles=None, format_override=None):
    """
    Renders a cinematic 9:16 Divine Reel using Hyperframes (rotating across
    'golden_glow', 'devotional_playbook', and 'heavenly_letter'), then muxes
    Christopher voiceover + sidechain-ducked devotional BGM.
    """
    hf_dir = os.path.join(BASE_DIR, "christian_hyperframes")
    if not (os.path.isdir(hf_dir) and shutil.which("npx")):
        return None

    import json as _json
    import re as _re

    total_dur = max(6.0, round(voice_duration + 0.35, 2))
    assets_dir = os.path.join(hf_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)

    single_path = visual_path[0] if (isinstance(visual_path, (list, tuple)) and visual_path) else visual_path
    bg_video, bg_image = "", ""
    if single_path and os.path.exists(single_path):
        ext = os.path.splitext(single_path)[1].lower()
        dest_name = f"bg_media{ext or '.jpg'}"
        dest_path = os.path.join(assets_dir, dest_name)
        shutil.copyfile(single_path, dest_path)
        if ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v"):
            bg_video = f"./assets/{dest_name}"
        else:
            bg_image = f"./assets/{dest_name}"

    divine_format = format_override or random.choice(["golden_glow", "devotional_playbook", "heavenly_letter"])
    scenes = _build_divine_scenes(headline, subtitles, total_dur)
    _attach_divine_icons(scenes, assets_dir)
    payload = {
        "duration": total_dur,
        "format": divine_format,
        "category": str(category or "DAILY PROMISE").upper(),
        "verseRef": str(verse_reference or "").strip(),
        "bgVideo": bg_video,
        "bgImage": bg_image,
        "scenes": scenes,
    }
    with open(os.path.join(hf_dir, "reel_data.js"), "w", encoding="utf-8") as f:
        f.write("window.REEL_DATA = " + _json.dumps(payload, ensure_ascii=False, indent=2) + ";\n")

    index_html_path = os.path.join(hf_dir, "index.html")
    if os.path.exists(index_html_path):
        with open(index_html_path, "r", encoding="utf-8") as f:
            html_src = f.read()
        html_src = _re.sub(r'data-duration="[^"]+"', f'data-duration="{total_dur:.2f}"', html_src, count=1)
        with open(index_html_path, "w", encoding="utf-8") as f:
            f.write(html_src)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_video = os.path.join(OUTPUT_DIR, f"christian_reel_{time.time_ns()}.mp4")
    raw_hf_mp4 = os.path.join(tempfile.gettempdir(), f"christian_hf_{time.time_ns()}.mp4")

    try:
        print(f"✨ Rendering Jesus Hears You Divine Reel with Hyperframes ({divine_format}, {total_dur:.1f}s, {len(scenes)} scenes)...")
        subprocess.run(
            ["npx", "--yes", "hyperframes@0.10.58", "render", "--output", raw_hf_mp4],
            cwd=hf_dir,
            check=True,
            timeout=600,
        )
        if not (os.path.exists(raw_hf_mp4) and os.path.getsize(raw_hf_mp4) > 50000):
            return None

        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        audio_dir = os.path.join(BASE_DIR, "assets", "audio")
        bg_tracks = sorted(glob.glob(os.path.join(audio_dir, "christian_bg*.mp3")))
        bg_music = random.choice(bg_tracks) if bg_tracks else (CHRISTIAN_BG_AUDIO_PATH if os.path.exists(CHRISTIAN_BG_AUDIO_PATH) else "")

        if bg_music and os.path.exists(bg_music) and os.path.getsize(bg_music) > 50000:
            a_filter = (
                f"[1:a]volume=1.0,asplit=2[av1][av2];"
                f"[2:a]volume=0.14,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
                f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
                f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", voice_audio_path, "-stream_loop", "-1", "-i", bg_music,
                "-filter_complex", a_filter, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", voice_audio_path,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_video if (os.path.exists(out_video) and os.path.getsize(out_video) > 50000) else None
    except Exception as e:
        print(f"Notice: Christian Hyperframes render fallback triggered ({e}); using FFmpeg composer.")
        return None
    finally:
        if os.path.exists(raw_hf_mp4):
            try:
                os.remove(raw_hf_mp4)
            except Exception:
                pass


def compose_christian_reel(visual_path, voice_audio_path, voice_duration, headline, verse_reference=None, category="promise", subtitles=None):
    """
    Composes a broadcast-quality 9:16 vertical Reel for 'Jesus Hears You':
    - Uses Hyperframes Divine Reel formats (golden_glow / devotional_playbook / heavenly_letter) first
    - Automatically falls back to FFmpeg composer if Hyperframes is unavailable
    """
    hf_out = compose_christian_reel_hyperframes(
        visual_path=visual_path,
        voice_audio_path=voice_audio_path,
        voice_duration=voice_duration,
        headline=headline,
        verse_reference=verse_reference,
        category=category,
        subtitles=subtitles,
    )
    if not hf_out:
        raise RuntimeError("Christian Hyperframes render failed (old FFmpeg fallback disabled).")
    return hf_out

    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_video = os.path.join(OUTPUT_DIR, f"christian_reel_{time.time_ns()}.mp4")

    # Seamless infinite loop: tight 0.35s tail so reel loops instantly without awkward pause
    total_duration = max(6.0, voice_duration + 0.35)

    sub_playlist, sub_files, sub_tmp_dir = None, [], None
    if subtitles:
        sub_playlist, sub_files, sub_tmp_dir = create_christian_word_subtitles(
            words=subtitles,
            width=VIDEO_WIDTH,
            height=VIDEO_HEIGHT,
            total_duration=total_duration
        )

    fps = 25
    total_frames = int(total_duration * fps)

    is_multi_image = isinstance(visual_path, (list, tuple)) and len(visual_path) > 1
    single_path = visual_path[0] if (isinstance(visual_path, (list, tuple)) and visual_path) else visual_path

    # Ensure rotating background devotional audio exists
    audio_dir = os.path.join(BASE_DIR, "assets", "audio")
    bg_tracks = sorted(glob.glob(os.path.join(audio_dir, "christian_bg*.mp3")))
    if bg_tracks:
        bg_music = random.choice(bg_tracks)
    elif os.path.exists(CHRISTIAN_BG_AUDIO_PATH):
        bg_music = CHRISTIAN_BG_AUDIO_PATH
    else:
        bg_music = os.path.join(audio_dir, "news_bg.mp3")

    christmas_frame = None
    christmas_snow = None
    christmas_bell = None

    category_mood_filters = {
        "promise": "colorbalance=rs=0.06:gs=0.03:bs=-0.04,eq=contrast=1.04:saturation=1.08",
        "prayer": "colorbalance=rs=-0.04:gs=0.0:bs=0.07,eq=brightness=-0.03:contrast=1.05:saturation=0.95",
        "mystery": "colorbalance=rs=0.05:gs=-0.01:bs=-0.06,eq=brightness=-0.04:contrast=1.08:saturation=1.05",
        "parable": "colorbalance=rs=0.04:gs=0.02:bs=-0.03,eq=contrast=1.03:saturation=1.02",
        "wisdom": "colorbalance=rs=0.02:gs=0.03:bs=0.02,eq=contrast=1.05:saturation=1.06",
    }
    mood_filter = category_mood_filters.get(str(category or "").lower(), category_mood_filters["promise"])

    video_exts = ('.mp4', '.mov', '.mkv', '.webm')
    valid_paths = [p for p in (visual_path if isinstance(visual_path, (list, tuple)) else [visual_path]) if p and os.path.exists(p)]
    video_paths = [p for p in valid_paths if str(p).lower().endswith(video_exts)]
    is_video_bg = bool(video_paths)

    if is_video_bg and len(video_paths) > 1:
        n = len(video_paths)
        seg_dur = total_duration / n
        input_args = []
        filter_parts = []
        concat_inputs = ""
        for i, vpath in enumerate(video_paths):
            input_args.extend(["-stream_loop", "-1", "-t", f"{seg_dur:.2f}", "-i", vpath])
            fade_str = ",fade=t=in:st=0:d=0.45" if i > 0 else ""
            filter_parts.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"fps={fps},setsar=1,{mood_filter}{fade_str}[v{i}];"
            )
            concat_inputs += f"[v{i}]"
        filter_parts.append(f"{concat_inputs}concat=n={n}:v=1:a=0[vbg];")
        base_idx = n
        base_v_prefix = "".join(filter_parts)
        v_cur = "[vbg]"
    elif is_video_bg:
        input_args = ["-stream_loop", "-1", "-i", video_paths[0]]
        base_idx = 1
        base_v_prefix = (
            f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"fps={fps},setsar=1,{mood_filter}[vbg];"
        )
        v_cur = "[vbg]"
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
            zoom_expr = "min(zoom+0.0006,1.06)" if i % 2 == 0 else "max(1.06-0.0006*on,1.0)"
            fade_str = ",fade=t=in:st=0:d=0.4" if i > 0 else ""
            filter_parts.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"zoompan=z='{zoom_expr}':d={slide_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps},{mood_filter}{fade_str}[v{i}];"
            )
            concat_inputs += f"[v{i}]"

        filter_parts.append(f"{concat_inputs}concat=n={n}:v=1:a=0[vslides];")
        base_idx = n
        base_v_prefix = "".join(filter_parts)
        v_cur = "[vslides]"
    else:
        img_target = single_path
        input_args = ["-loop", "1", "-i", img_target]
        base_idx = 1
        base_v_prefix = (
            f"[0:v]loop=loop=-1:size=1:start=0,"
            f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"zoompan=z='min(zoom+0.00025,1.05)':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps},{mood_filter}[vzoomed];"
        )
        v_cur = "[vzoomed]"

    extra_inputs = ["-i", voice_audio_path, "-i", bg_music]
    voice_idx = base_idx
    bg_audio_idx = base_idx + 1
    next_idx = base_idx + 2

    xmas_idx = snow_idx = bell_idx = sub_idx = None
    if christmas_frame:
        extra_inputs.extend(["-i", christmas_frame])
        xmas_idx = next_idx
        next_idx += 1
    if christmas_snow:
        extra_inputs.extend(["-loop", "1", "-r", str(fps), "-i", christmas_snow])
        snow_idx = next_idx
        next_idx += 1
    if christmas_bell:
        extra_inputs.extend(["-loop", "1", "-r", str(fps), "-i", christmas_bell])
        bell_idx = next_idx
        next_idx += 1
    if sub_playlist:
        extra_inputs.extend(["-f", "concat", "-safe", "0", "-i", sub_playlist])
        sub_idx = next_idx
        next_idx += 1

    cta_png = _create_christian_cta_png(os.path.join(OUTPUT_DIR, f"christian_cta_{time.time_ns()}.png"))
    cta_idx = None
    if cta_png and os.path.exists(cta_png):
        extra_inputs.extend(["-i", cta_png])
        cta_idx = next_idx
        next_idx += 1

    base_v_filter = base_v_prefix + _build_overlay_chain(
        v_cur, snow_idx, xmas_idx, bell_idx, sub_idx,
        cta_idx=cta_idx, total_duration=total_duration, fps=fps
    )

    # Peaceful sidechain ducking: background piano softly dips when voiceover speaks
    audio_filter = (
        f"[{voice_idx}:a]volume=1.0,asplit=2[avoice1][avoice2];"
        f"[{bg_audio_idx}:a]volume=0.08,afade=t=out:st={total_duration - 2.0}:d=2.0[abg];"
        f"[abg][avoice1]sidechaincompress=threshold=0.035:ratio=4.0:attack=80:release=400[ducked_bg];"
        f"[avoice2][ducked_bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
    )

    filter_complex = base_v_filter + audio_filter

    cmd = [
        ffmpeg, "-y",
        "-threads", "0",
        *input_args,
        *extra_inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        *get_video_encode_args(),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-t", str(total_duration),
        "-movflags", "+faststart",
        out_video
    ]

    try:
        print(f"🎬 Rendering 'Jesus Hears You' Reel with FFmpeg ({total_duration:.1f}s)...")
        subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=max(180, int(total_duration * 20)))
        if not os.path.exists(out_video) or os.path.getsize(out_video) < 20_000:
            raise RuntimeError("Rendered reel is missing or unexpectedly small")
        print(f"🎉 'Jesus Hears You' Reel rendered successfully: {out_video}")
        return out_video
    except subprocess.CalledProcessError as e:
        print(f"FFmpeg error: {e.stderr}")
        return None
    finally:
        if sub_tmp_dir and os.path.exists(sub_tmp_dir):
            shutil.rmtree(sub_tmp_dir, ignore_errors=True)
