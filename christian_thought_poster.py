"""
Jesus Hears You — 1:1 Daily Christian Thought Image Poster & Facebook Publisher.

1. Generates a fresh, deeply comforting 1–2 sentence Christian thought + Bible verse via Gemini (with curated fallback).
2. Fetches a unique, copyright-free Jesus background image via Pixabay (with local assets/jesus_visuals/ backup).
3. Renders a studio-grade 1080x1080 (1:1) faith poster with golden frame, vignette, and crisp typography.
4. Publishes directly to the 'Jesus Hears You' Facebook Page via Graph API /{page_id}/photos.
"""

import argparse
import datetime
import hashlib
import json
import os
import random
import time
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from config import (
    ASSETS_DIR,
    BASE_DIR,
    GEMINI_API_KEY,
    OUTPUT_DIR,
    redact_url_secrets,
)
from fb_publisher import publish_christian_photo_to_facebook
from pixabay_fetcher import fetch_pixabay_jesus_image

THOUGHT_SEEN_FILE = os.path.join(BASE_DIR, "christian_thought_seen.json")
THOUGHT_HISTORY_FILE = os.path.join(BASE_DIR, "christian_thought_history.json")
THOUGHT_DAILY_TARGET = int(os.getenv("CHRISTIAN_THOUGHT_DAILY_TARGET", "3"))

EVERGREEN_THOUGHTS = [
    ("GOD'S PROMISE", "Even when you cannot see the way ahead, Jesus is already making a path for your peace.", "Isaiah 41:10"),
    ("MORNING GRACE", "Every silent prayer you whispered in tears has already been heard by the One who loves you most.", "Psalm 34:17"),
    ("DAILY STRENGTH", "You do not have to carry tomorrow's worries today. Place them in Jesus's hands and rest.", "Matthew 11:28"),
    ("UNSHAKABLE PEACE", "When the storm feels louder than your faith, remember the One who calms the wind walks beside you.", "Mark 4:39"),
    ("GOD'S TIMING", "A delay in your life is never a denial of God's love. Trust His timing—He is preparing something greater.", "Jeremiah 29:11"),
    ("FAITH & HOPE", "No darkness is too deep for the light of Christ to reach you right where you are today.", "John 1:5"),
    ("DIVINE PROTECTION", "Walk boldly into this day knowing the Lord goes before you and guards every step you take.", "Deuteronomy 31:8"),
    ("HEART OF GRATITUDE", "Before you ask God for what is next, thank Him for how far His grace has already carried you.", "1 Thessalonians 5:18"),
    ("RENEWED SPIRIT", "Your past mistakes do not define your future when you are held in the mercy of Jesus.", "2 Corinthians 5:17"),
    ("NIGHT PRAYER", "Release every fear tonight. The Shepherd who watches over you never slumbers and never sleeps.", "Psalm 121:4"),
]


def _load_json(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path: str, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_today_thought_post_count() -> int:
    today = datetime.date.today().strftime("%Y-%m-%d")
    hist = _load_json(THOUGHT_HISTORY_FILE, [])
    return sum(1 for h in hist if str(h.get("timestamp", "")).startswith(today) and h.get("photo_id"))


def generate_jesus_thought() -> dict:
    """Generates a fresh, heartfelt 1:1 Christian thought + Bible verse via Gemini (with fallback)."""
    seen = set(_load_json(THOUGHT_SEEN_FILE, []))
    if GEMINI_API_KEY:
        prompt = (
            "You are the writer for 'Jesus Hears You', a warm, comforting Christian Facebook Page.\n"
            "Write ONE deeply comforting, direct Bible-promise Christian thought for a 1:1 square image poster (direct comforting scripture promises perform best).\n"
            "Return ONLY valid JSON with these exact keys:\n"
            '- "theme": short 2-word uppercase label (e.g. "GOD\'S PROMISE", "STRONG TOWER", "DAILY PEACE")\n'
            '- "thought": 12 to 22 words of direct, heartfelt Bible-based encouragement (plain English, no emojis, no quotes around it)\n'
            '- "verse_ref": exact matching Bible verse reference (e.g. "Proverbs 18:10", "Isaiah 41:10", "Psalm 23:1")\n'
            '- "latam_line": short 1-line Spanish/Portuguese summary (max 58 chars, e.g. "Dios te guarda hoy • Deus cuida de você hoje")\n'
            '- "caption": warm English 2-line Facebook caption inviting readers to type AMEN, followed by a 1-line Spanish translation (starting with 🇪🇸) and a 1-line Portuguese translation (starting with 🇧🇷), plus 6 hashtags including #JesusHearsYou #DailyBlessing #JesusLovesYou #DiosTeBendiga #DeusTeAbençoe #Amen\n'
            '- "seed_comment": 1-line warm engagement comment in English + Spanish/Portuguese asking viewers to type AMEN / AMÉN / AMÉM'
        )
        for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
                r = requests.post(
                    url,
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                    timeout=25,
                )
                if r.status_code != 200:
                    continue
                cands = r.json().get("candidates") or []
                parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                raw = "".join(p.get("text", "") for p in parts).strip()
                if "```" in raw:
                    raw = raw.split("```")[1]
                    if raw.startswith("json"):
                        raw = raw[4:]
                data = json.loads(raw.strip())
                thought_txt = (data.get("thought") or "").strip().strip('"')
                if thought_txt and len(thought_txt.split()) >= 8:
                    tid = hashlib.sha256(thought_txt.lower().encode()).hexdigest()[:12]
                    if tid not in seen:
                        data["thought"] = thought_txt
                        data["theme"] = (data.get("theme") or "DAILY BLESSING").upper()[:24]
                        data["verse_ref"] = (data.get("verse_ref") or "Psalm 23:1").strip()
                        data["latam_line"] = (data.get("latam_line") or "Dios está contigo hoy • Deus está com você hoje").strip()[:64]
                        return data
            except Exception as e:
                print(f"Notice: Gemini thought notice ({model_name}): {redact_url_secrets(e)}")

    unseen = [t for t in EVERGREEN_THOUGHTS if hashlib.sha256(t[1].lower().encode()).hexdigest()[:12] not in seen]
    theme, thought, verse_ref = random.choice(unseen or EVERGREEN_THOUGHTS)
    return {
        "theme": theme,
        "thought": thought,
        "verse_ref": verse_ref,
        "latam_line": "Dios está contigo hoy • Deus está com você hoje",
        "caption": (
            f"✨ {thought}\n\n"
            f"🙏 Type AMEN if you receive this blessing today!\n"
            f"🇪🇸 Escribe AMÉN si confías en Jesús hoy 🙏\n"
            f"🇧🇷 Digite AMÉM se você confia em Jesus hoje 🙏\n\n"
            f"#JesusHearsYou #DailyBlessing #JesusLovesYou #DiosTeBendiga #DeusTeAbençoe #Amen"
        ),
        "seed_comment": "🙏 Type AMEN / AMÉN / AMÉM below if you trust Jesus with your day! ❤️",
    }


def fetch_free_jesus_square_bg() -> str:
    """Fetches a free, unique Jesus image from Pixabay with local assets/jesus_visuals/ fallback."""
    queries = ["jesus christ light", "jesus christ blessing", "jesus christ cross sunlight", "jesus christ heaven"]
    random.shuffle(queries)
    for q in queries[:3]:
        try:
            img_path = fetch_pixabay_jesus_image(query=q, orientation="all", min_width=800, min_height=800)
            if img_path and os.path.exists(img_path) and os.path.getsize(img_path) > 15000:
                return img_path
        except Exception as e:
            print(f"Notice: Pixabay Jesus image fetch notice: {redact_url_secrets(e)}")

    vis_dir = os.path.join(ASSETS_DIR, "jesus_visuals")
    if os.path.isdir(vis_dir):
        locals_list = [os.path.join(vis_dir, f) for f in os.listdir(vis_dir) if f.lower().endswith((".jpg", ".jpeg", ".png"))]
        if locals_list:
            return random.choice(locals_list)
    raise FileNotFoundError("No Jesus background image available.")


def _load_font(size: int, serif: bool = False):
    serif_paths = (
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    )
    sans_paths = (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    )
    for fp in (serif_paths + sans_paths) if serif else (sans_paths + serif_paths):
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_jesus_thought_poster(bg_path: str, theme: str, thought: str, verse_ref: str, out_path: str, latam_line: str = "") -> str:
    """Renders a 1080x1080 (1:1) studio-grade Jesus Thought poster PNG."""
    W = H = 1080
    base = Image.open(bg_path).convert("RGB")
    base = ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS, centering=(0.5, 0.28))
    base = ImageEnhance.Contrast(base).enhance(1.08)
    base = ImageEnhance.Color(base).enhance(1.06)
    canvas = base.convert("RGBA")

    # Smooth cinematic gradient: luminous top (Jesus visible), deep warm navy-charcoal bottom for text
    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    for y in range(H):
        if y < 140:
            alpha = int(105 * (1.0 - y / 140.0))
        elif y < 410:
            alpha = 0
        else:
            frac = min(1.0, (y - 410) / float(H - 410))
            alpha = int(228 * (frac ** 1.15))
        gdraw.line([(0, y), (W, y)], fill=(8, 12, 24, alpha))
    canvas = Image.alpha_composite(canvas, grad)

    draw = ImageDraw.Draw(canvas)

    # Subtle golden double border frame
    draw.rounded_rectangle([(24, 24), (W - 24, H - 24)], radius=24, outline=(251, 191, 36, 150), width=3)
    draw.rounded_rectangle([(36, 36), (W - 36, H - 36)], radius=18, outline=(251, 191, 36, 65), width=1)

    # Top frosted pill badge
    f_badge = _load_font(26, serif=False)
    badge_txt = f"{(theme or 'DAILY BLESSING').upper()}  •  JESUS HEARS YOU"
    bb = draw.textbbox((0, 0), badge_txt, font=f_badge)
    bw = bb[2] - bb[0]
    pill_w = min(W - 120, bw + 72)
    px0, py0, px1, py1 = (W - pill_w) // 2, 58, (W + pill_w) // 2, 118
    draw.rounded_rectangle([(px0, py0), (px1, py1)], radius=30, fill=(10, 15, 30, 205), outline=(251, 191, 36, 220), width=2)
    draw.text(((W - bw) // 2, (py0 + py1) // 2 - (bb[3] + bb[1]) // 2), badge_txt, font=f_badge, fill=(252, 211, 77, 255))

    # Wrap main thought cleanly into centered lines
    f_quote = _load_font(48 if len(thought) <= 105 else 42, serif=True)
    max_text_w = W - 150
    words = thought.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        tb = draw.textbbox((0, 0), test, font=f_quote)
        if (tb[2] - tb[0]) <= max_text_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lines = lines[:5]

    line_h = 66 if len(thought) <= 105 else 58
    block_h = len(lines) * line_h
    y_start = max(510, 815 - block_h)

    for i, ln in enumerate(lines):
        lb = draw.textbbox((0, 0), ln, font=f_quote)
        lx = (W - (lb[2] - lb[0])) // 2
        ly = y_start + i * line_h
        # Soft drop shadow + crisp white text
        draw.text((lx + 3, ly + 4), ln, font=f_quote, fill=(0, 0, 0, 190))
        draw.text((lx, ly), ln, font=f_quote, fill=(255, 255, 255, 255))

    # Gold divider + Bible verse reference
    vy = y_start + block_h + 26
    f_ref = _load_font(30, serif=False)
    ref_txt = (verse_ref or "Psalm 23:1").upper()
    rb = draw.textbbox((0, 0), ref_txt, font=f_ref)
    rw = rb[2] - rb[0]
    rx = (W - rw) // 2
    draw.line([(rx - 70, vy + 18), (rx - 18, vy + 18)], fill=(251, 191, 36, 200), width=3)
    draw.text((rx, vy), ref_txt, font=f_ref, fill=(252, 211, 77, 255))
    draw.line([(rx + rw + 18, vy + 18), (rx + rw + 70, vy + 18)], fill=(251, 191, 36, 200), width=3)

    # Optional 1-line Spanish/Portuguese subtitle inside the poster for LATAM scroll-stop
    sub_latam = (latam_line or "Dios está contigo hoy • Deus está com você hoje").strip()
    if sub_latam:
        f_latam = _load_font(22, serif=False)
        lb2 = draw.textbbox((0, 0), sub_latam, font=f_latam)
        draw.text(((W - (lb2[2] - lb2[0])) // 2, vy + 46), sub_latam, font=f_latam, fill=(253, 230, 138, 225))

    # Bottom subtle engagement prompt
    f_foot = _load_font(26, serif=False)
    foot_txt = 'Type "AMEN" if you trust Jesus today'
    fb = draw.textbbox((0, 0), foot_txt, font=f_foot)
    draw.text(((W - (fb[2] - fb[0])) // 2, H - 86), foot_txt, font=f_foot, fill=(226, 232, 240, 235))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    canvas.convert("RGB").save(out_path, "PNG", optimize=True)
    return out_path


def run_jesus_thought_cycle(dry_run: bool = False, force: bool = False) -> dict:
    if not dry_run and not force:
        cnt = get_today_thought_post_count()
        if cnt >= THOUGHT_DAILY_TARGET:
            print(f"✝️ Daily Jesus Thought photo target reached ({cnt}/{THOUGHT_DAILY_TARGET}). Skipping.")
            return {"success": True, "skipped": True}

    data = generate_jesus_thought()
    bg_path = fetch_free_jesus_square_bg()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_png = os.path.join(OUTPUT_DIR, f"jesus_thought_{int(time.time())}.png")
    render_jesus_thought_poster(
        bg_path, data["theme"], data["thought"], data["verse_ref"], out_png,
        latam_line=data.get("latam_line", ""),
    )

    print(f"✝️ Rendered 1:1 Jesus Thought Poster: {out_png}")
    print(f"   Theme: {data['theme']} | Verse: {data['verse_ref']}")
    print(f"   Thought: {data['thought']}")

    if dry_run:
        return {"success": True, "dry_run": True, "image_path": out_png, "data": data}

    res = publish_christian_photo_to_facebook(out_png, data["caption"], seed_comment=data.get("seed_comment", ""))
    if res.get("success"):
        print(f"🎉 Published 1:1 Jesus Thought Photo to Facebook: {res.get('url')}")
        seen = _load_json(THOUGHT_SEEN_FILE, [])
        tid = hashlib.sha256(data["thought"].lower().encode()).hexdigest()[:12]
        if tid not in seen:
            seen.append(tid)
            _save_json(THOUGHT_SEEN_FILE, seen[-300:])
        hist = _load_json(THOUGHT_HISTORY_FILE, [])
        hist.insert(0, {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "theme": data["theme"],
            "thought": data["thought"],
            "verse_ref": data["verse_ref"],
            "photo_id": res.get("photo_id"),
            "url": res.get("url"),
        })
        _save_json(THOUGHT_HISTORY_FILE, hist[:50])
        return {"success": True, "fb": res, "image_path": out_png}

    print(f"⚠️ Jesus Thought Photo publish failed: {res.get('error')}")
    return {"success": False, "error": res.get("error")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Jesus Hears You 1:1 Daily Thought Poster Publisher")
    parser.add_argument("--dry-run", action="store_true", help="Render 1:1 poster without publishing")
    parser.add_argument("--force", action="store_true", help="Ignore daily post target")
    args = parser.parse_args()
    result = run_jesus_thought_cycle(dry_run=args.dry_run, force=args.force)
    if not result.get("success"):
        raise SystemExit(1)
