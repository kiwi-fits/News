import glob
import os
import random
import shutil
import subprocess
import tempfile
import time
from config import BASE_DIR, CHRISTIAN_BG_AUDIO_PATH, OUTPUT_DIR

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

    for old_bg in glob.glob(os.path.join(assets_dir, "bg_media*")):
        try:
            os.remove(old_bg)
        except OSError:
            pass

    raw_paths = visual_path if isinstance(visual_path, (list, tuple)) else [visual_path]
    valid_paths = [p for p in raw_paths if p and os.path.exists(p)][:2]
    bg_clips = []
    for ci, src_path in enumerate(valid_paths):
        ext = os.path.splitext(src_path)[1].lower() or ".jpg"
        dest_name = f"bg_media_{ci}{ext}"
        dest_path = os.path.join(assets_dir, dest_name)
        shutil.copyfile(src_path, dest_path)
        is_vid = ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v")
        bg_clips.append({"type": "video" if is_vid else "image", "src": f"./assets/{dest_name}"})

    bg_video = bg_clips[0]["src"] if (bg_clips and bg_clips[0]["type"] == "video") else ""
    bg_image = bg_clips[0]["src"] if (bg_clips and bg_clips[0]["type"] == "image") else ""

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
        "bgClips": bg_clips,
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
    """Composes a 9:16 Divine Reel for 'Jesus Hears You' using Hyperframes."""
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
        raise RuntimeError("Christian Hyperframes render failed.")
    return hf_out
