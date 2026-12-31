"""
Jesus Hears You — 2D Animated Cartoon Storybook Bible Parables Pipeline (Hyperframes).

1. Uses Gemini to write a fresh, heartwarming 4-scene Bible Parable / Storyboard with a locked character description.
2. Generates 4 consistent 9:16 2D Disney/Pixar-style cartoon illustrations via Gemini Native Image Generation
   (`gemini-3.1-flash-lite-image` / `gemini-3.1-flash-image` / `gemini-2.5-flash-image`).
3. Synthesizes warm neural voiceover per scene via Edge-TTS.
4. Renders the 9:16 animated 2D storybook video in `storybook_hyperframes/` (camera pan/zoom, sunbeams,
   floating golden sparkles, filling progress dots, word-by-word captions) + soft piano BGM.
5. Publishes directly to 'Jesus Hears You' Facebook Reels & YouTube Shorts.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import requests
from PIL import Image

from config import BASE_DIR, OUTPUT_DIR, GEMINI_API_KEY, ENABLE_YOUTUBE_CHRISTIAN_PUBLISH, redact_url_secrets
from voice_generator import generate_english_voiceover
from fb_publisher import publish_christian_reel_to_facebook
from youtube_publisher import publish_to_youtube_shorts, is_youtube_configured

STORYBOOK_SEEN_FILE = os.path.join(BASE_DIR, "christian_storybook_seen.json")
STORYBOOK_HISTORY_FILE = os.path.join(BASE_DIR, "christian_storybook_history.json")

STORY_THEMES = [
    "The Parable of the Mustard Seed (Matthew 13:31)",
    "The Good Samaritan (Luke 10:25-37)",
    "The Lost Sheep Found by the Good Shepherd (Luke 15:4-7)",
    "Jesus Calms the Storm on the Sea (Mark 4:39)",
    "David's Courage Against Goliath (1 Samuel 17:45)",
    "Daniel Protected in the Lions' Den (Daniel 6:22)",
    "The Five Loaves and Two Fish Miracle (John 6:9-11)",
    "The Prodigal Son Welcomed Home (Luke 15:20)",
    "Noah's Ark and the Rainbow Promise (Genesis 9:13)",
    "The House Built on the Solid Rock (Matthew 7:24)",
    "Peter Walking on Water Toward Jesus (Matthew 14:29)",
    "The Widow's Two Small Coins (Mark 12:42)",
]

STYLE_SUFFIX = (
    "2D Disney Pixar animated storybook cartoon illustration, warm cinematic golden lighting, "
    "vibrant colors, expressive cel-shaded 2D animation art, vertical 9:16 portrait composition, "
    "no text, no words, no letters, no watermark"
)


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


def _ffprobe_dur(path: str) -> float:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=15,
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def generate_storybook_script() -> dict:
    """Generates a 4-scene consistent 2D Bible Cartoon Storyboard via Gemini."""
    seen = set(_load_json(STORYBOOK_SEEN_FILE, []))
    unseen_themes = [t for t in STORY_THEMES if hashlib.sha256(t.lower().encode()).hexdigest()[:10] not in seen]
    chosen_theme = random.choice(unseen_themes or STORY_THEMES)

    if GEMINI_API_KEY:
        prompt = (
            f"You are the storyteller for 'Jesus Hears You', creating a 2D animated Bible Storybook Reel.\n"
            f"Topic: {chosen_theme}\n"
            "Write a deeply touching, cinematic 4-scene 2D cartoon story (~28-36 seconds total).\n"
            "Return ONLY valid JSON with these exact keys:\n"
            '- "title": short 3-5 word title with 1 sparkle emoji (e.g. "✨ The Mustard Seed of Faith")\n'
            '- "verse_ref": Bible verse reference (e.g. "Matthew 13:31")\n'
            '- "character_desc": concise locked visual description of the main character so they look identical in all 4 scenes\n'
            '- "caption": warm 3-line Facebook/YouTube caption inviting viewers to type AMEN, plus 1 Spanish line (🇪🇸) and 1 Portuguese line (🇧🇷), plus 6 hashtags including #JesusHearsYou #BibleStory #2DAnimation #Amen\n'
            '- "scenes": array of EXACTLY 4 objects, each with:\n'
            '    - "label": 2-3 word uppercase scene badge (e.g. "THE TINY SEED")\n'
            '    - "narration": 15-22 words of warm spoken narration (plain English, no emojis)\n'
            '    - "visual_prompt": detailed 2D cartoon scene description featuring the main character'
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
                    timeout=30,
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
                if isinstance(data.get("scenes"), list) and len(data["scenes"]) == 4:
                    data["theme_key"] = chosen_theme
                    return data
            except Exception as e:
                print(f"Notice: Gemini storyboard notice ({model_name}): {redact_url_secrets(e)}")

    return {
        "theme_key": chosen_theme,
        "title": "✨ The Mustard Seed of Faith",
        "verse_ref": "Matthew 13:31",
        "character_desc": "a kind young shepherd boy with curly brown hair wearing a simple blue tunic and brown sandals",
        "caption": (
            "✨ Never underestimate what God can grow from your small faith.\n\n"
            "🙏 Type AMEN if you trust God with your miracle today!\n"
            "🇪🇸 Escribe AMÉN si confías en Dios hoy 🙏\n"
            "🇧🇷 Digite AMÉM se você confia em Deus hoje 🙏\n\n"
            "#JesusHearsYou #BibleStory #2DAnimation #Faith #ChristianReels #Amen"
        ),
        "scenes": [
            {"label": "THE TINY SEED", "narration": "A young boy held a tiny mustard seed in his hand and wondered how something so small could ever matter.",
             "visual_prompt": "kneeling in a sunlit green meadow holding a tiny glowing golden mustard seed in his palm with wonder"},
            {"label": "PLANTED IN FAITH", "narration": "Even when the sky turned dark and the rain poured down, he trusted God and planted the seed in faith.",
             "visual_prompt": "gently planting a tiny seed into rich soil under soft gentle rain with warm golden sunbeams breaking through clouds"},
            {"label": "SILENT GROWTH", "narration": "Days passed in silence, yet beneath the ground, God was already working a miracle he could not see.",
             "visual_prompt": "close-up of a vibrant green sprout glowing with golden light pushing through dark soil while the boy smiles nearby"},
            {"label": "A MIGHTY TREE", "narration": "Soon it grew into a mighty tree where birds found rest. Never underestimate what God can grow from your small faith.",
             "visual_prompt": "standing joyfully beside a giant radiant golden-lit tree full of colorful singing birds under warm sunset sunbeams"},
        ],
    }


def generate_cartoon_scene_image(prompt: str, out_jpg: str) -> str | None:
    """Generates a 9:16 2D cartoon illustration using Gemini Native Image Generation."""
    if not GEMINI_API_KEY:
        return None
    full_prompt = f"{prompt}. {STYLE_SUFFIX}"
    for model_name in ("gemini-3.1-flash-lite-image", "gemini-3.1-flash-image", "gemini-2.5-flash-image"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
            payload = {
                "contents": [{"parts": [{"text": full_prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            }
            r = requests.post(url, json=payload, timeout=60)
            if r.status_code != 200:
                print(f"Notice: Image model {model_name} HTTP {r.status_code}")
                continue
            for cand in (r.json().get("candidates") or []):
                for part in ((cand.get("content") or {}).get("parts") or []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        raw_bytes = base64.b64decode(inline["data"])
                        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
                        img.save(out_jpg, "JPEG", quality=92)
                        return out_jpg
        except Exception as e:
            print(f"Notice: Gemini image notice ({model_name}): {redact_url_secrets(e)}")
    return None


def run_christian_storybook_cycle(dry_run: bool = False) -> dict:
    hf_dir = os.path.join(BASE_DIR, "storybook_hyperframes")
    assets_dir = os.path.join(hf_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    story = generate_storybook_script()
    char_desc = (story.get("character_desc") or "").strip()
    print(f"\n🎨 Generating 2D Animated Bible Storybook: {story['title']} ({story.get('verse_ref', '')})")

    hf_scenes = []
    audio_parts = []
    temp_files = []
    cur_t = 0.0

    for idx, sc in enumerate(story["scenes"][:4]):
        img_dst = os.path.join(assets_dir, f"scene_{idx}.jpg")
        vp = f"{char_desc}, {sc.get('visual_prompt', '')}" if char_desc else sc.get("visual_prompt", "")
        print(f"   🖼️ Scene {idx + 1}/4: {sc.get('label', '')}...")
        ok_img = generate_cartoon_scene_image(vp, img_dst)
        if not ok_img:
            return {"success": False, "error": f"Failed to generate 2D cartoon image for scene {idx + 1}"}

        mp3, dur = generate_english_voiceover(sc["narration"], voice="en-US-AndrewNeural")
        if not mp3 or not os.path.exists(mp3):
            return {"success": False, "error": f"Voiceover failed for scene {idx + 1}"}
        temp_files.append(mp3)
        dur = max(3.5, round(float(dur), 2))
        audio_parts.append(mp3)
        hf_scenes.append({
            "label": (sc.get("label") or f"SCENE {idx + 1}").upper()[:26],
            "text": sc["narration"],
            "image": f"./assets/scene_{idx}.jpg",
            "start": round(cur_t, 2),
            "end": round(cur_t + dur, 2),
        })
        cur_t += dur

    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    with tempfile.TemporaryDirectory(prefix="storybook_") as tmp_dir:
        concat_txt = os.path.join(tmp_dir, "audio_list.txt")
        voice_all = os.path.join(tmp_dir, "voice_all.mp3")
        with open(concat_txt, "w", encoding="utf-8") as cf:
            for p in audio_parts:
                cf.write(f"file '{os.path.abspath(p)}'\n")
        subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c:a", "libmp3lame", "-b:a", "192k", voice_all],
            check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        total_dur = max(10.0, round(_ffprobe_dur(voice_all) + 0.4, 2))
        hf_scenes[-1]["end"] = total_dur

        with open(os.path.join(hf_dir, "reel_data.js"), "w", encoding="utf-8") as f:
            f.write("window.REEL_DATA = " + json.dumps({"title": story["title"], "duration": total_dur, "scenes": hf_scenes}, ensure_ascii=False, indent=2) + ";\n")

        idx_html = os.path.join(hf_dir, "index.html")
        src = open(idx_html, "r", encoding="utf-8").read()
        src = re.sub(r'data-duration="[^"]+"', f'data-duration="{total_dur:.2f}"', src, count=1)
        open(idx_html, "w", encoding="utf-8").write(src)

        raw_mp4 = os.path.join(tmp_dir, "storybook_raw.mp4")
        print(f"✨ Rendering 2D Storybook with Hyperframes ({total_dur:.1f}s, {len(hf_scenes)} scenes)...")
        subprocess.run(["npx", "--yes", "hyperframes@0.10.58", "render", "--output", raw_mp4], cwd=hf_dir, check=True, timeout=600)

        out_video = os.path.join(OUTPUT_DIR, f"christian_storybook_{int(time.time())}.mp4")
        bgm = os.path.join(BASE_DIR, "assets", "audio", "christian_piano_bg.mp3")
        if os.path.exists(bgm) and os.path.getsize(bgm) > 50000:
            af = (
                f"[1:a]volume=1.0,asplit=2[av1][av2];"
                f"[2:a]volume=0.14,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
                f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
                f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-i", raw_mp4, "-i", voice_all, "-stream_loop", "-1", "-i", bgm,
                "-filter_complex", af, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video,
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-i", raw_mp4, "-i", voice_all, "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video,
            ]
        subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    if dry_run:
        print(f"🧪 2D Storybook dry-run complete: {out_video}")
        return {"success": True, "dry_run": True, "video_path": out_video}

    fb_res = publish_christian_reel_to_facebook(video_path=out_video, caption=story["caption"])
    yt_res = None
    if ENABLE_YOUTUBE_CHRISTIAN_PUBLISH and is_youtube_configured("christian"):
        yt_res = publish_to_youtube_shorts(
            video_path=out_video,
            headline=story["title"],
            verse_ref=story.get("verse_ref", ""),
            caption=story["caption"],
            category_name="2D Bible Story",
        )

    if fb_res.get("success") or (yt_res and yt_res.get("success")):
        seen = _load_json(STORYBOOK_SEEN_FILE, [])
        tkey = hashlib.sha256(story.get("theme_key", story["title"]).lower().encode()).hexdigest()[:10]
        if tkey not in seen:
            seen.append(tkey)
            _save_json(STORYBOOK_SEEN_FILE, seen[-100:])
        hist = _load_json(STORYBOOK_HISTORY_FILE, [])
        hist.insert(0, {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "title": story["title"],
            "verse_ref": story.get("verse_ref", ""),
            "fb_video_id": fb_res.get("video_id"),
            "youtube_video_id": yt_res.get("video_id") if yt_res else None,
        })
        _save_json(STORYBOOK_HISTORY_FILE, hist[:30])
        try:
            os.remove(out_video)
        except Exception:
            pass
        return {"success": True, "fb": fb_res, "yt": yt_res}

    return {"success": False, "error": fb_res.get("error", "Publish failed")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Jesus Hears You 2D Cartoon Storybook Publisher")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    res = run_christian_storybook_cycle(dry_run=args.dry_run)
    if not res.get("success"):
        raise SystemExit(1)
