"""
2-Hour Tamil Breaking News Bulletin Pipeline (Hyperframes).

Collects the top 4-5 fresh unseen Tamil breaking news stories, synthesizes crisp
Anbu neural voiceover for each story, fetches a real moving HD Pixabay B-roll video
per story, renders ONE high-retention multi-story bulletin Reel with top filling
progress dots + Headline-to-Subtitle safe-zone transitions in Hyperframes, and
publishes to Facebook Reels + YouTube Shorts.
"""

import argparse
import datetime
import glob
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import requests
from PIL import Image

from config import BASE_DIR, OUTPUT_DIR, BG_AUDIO_PATH, ENABLE_YOUTUBE_NEWS_PUBLISH
from news_fetcher import fetch_latest_news
from ai_rewriter import process_story, strip_channel_names
from media_extractor import extract_media_urls, download_authentic_image, clean_image_watermarks_and_text
from voice_generator import generate_tamil_voiceover
from pixabay_fetcher import fetch_news_broll_videos
from pipeline import is_article_seen, is_article_duplicate_topic, is_dry_admin_notice, mark_article_seen, record_seen_topic, save_history, prune_stale_media
from fb_publisher import publish_reel_to_facebook
from fb_comment_bot import post_news_seed_comment
from youtube_publisher import publish_news_to_youtube_shorts, is_youtube_configured

CATEGORY_BADGES = {
    "breaking": "முக்கிய செய்தி",
    "local": "இலங்கை செய்தி",
    "world": "உலகச் செய்தி",
    "politics": "அரசியல்",
    "economy": "பொருளாதாரம்",
    "sports": "விளையாட்டு",
}


def _ffprobe_dur(path: str) -> float:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=15
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def _score_tamil_hook_strength(art: dict) -> int:
    """Ranks Tamil news stories so the most urgent / human-interest story leads as Story #1."""
    text = f"{art.get('title', '')} {art.get('summary', '')}".lower()
    score = 0
    high_impact = (
        "அதிர்ச்சி", "நெகிழ்ச்சி", "எச்சரிக்கை", "அவசர", "விபத்து", "தீடீர்", "திடீர்",
        "விலை", "குறைப்பு", "உயர்வு", "மழை", "வெள்ளம்", "கிரிக்கெட்", "மாணவர்", "சிறுவர்",
        "breaking", "urgent", "shock", "alert", "gold", "fuel", "rain", "cricket",
    )
    for kw in high_impact:
        if kw in text:
            score += 3
    if (art.get("category") or "").lower() in ("breaking", "local"):
        score += 2
    return score


def collect_fresh_bulletin_stories(max_stories: int = 4) -> list[dict]:
    """Collects top 4-5 fresh, non-duplicate, non-admin Tamil breaking news articles, hook-ranked."""
    articles = fetch_latest_news() or []
    picked = []
    seen_titles = set()
    for art in articles:
        if len(picked) >= max_stories * 2:
            break
        title = (art.get("title") or "").strip()
        if not title or len(title) < 15:
            continue
        if is_dry_admin_notice(title) or is_article_seen(art):
            continue
        is_dup, _ = is_article_duplicate_topic(title, art.get("summary", ""))
        if is_dup:
            continue
        low = title.lower()[:45]
        if low in seen_titles:
            continue
        seen_titles.add(low)
        picked.append(art)
    picked.sort(key=_score_tamil_hook_strength, reverse=True)
    picked = picked[:max_stories]
    if len(picked) == 1 and _score_tamil_hook_strength(picked[0]) < 3:
        print("Notice: Only 1 low-urgency Tamil story found; holding bulletin for stronger breaking mix.")
        return []
    return picked


def _get_bulletin_time_window() -> str:
    """Returns the current 2-hour bulletin window in IST/SLST, e.g. '2:00 PM - 4:00 PM'."""
    now = datetime.datetime.now()
    end_hour = now.hour
    start_dt = now.replace(minute=0, second=0, microsecond=0) - datetime.timedelta(hours=2)
    end_dt = now.replace(minute=0, second=0, microsecond=0)
    fmt = lambda dt: dt.strftime("%I:%M %p").lstrip("0")
    return f"{fmt(start_dt)} - {fmt(end_dt)}"


def _download_news_image(url: str, out_path: str) -> str:
    """Downloads and validates an original news article image as a clean JPEG."""
    if not url or not str(url).startswith(("http://", "https://")):
        return ""
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
        if r.status_code == 200 and len(r.content) > 8000:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            if img.width >= 320 and img.height >= 200:
                img.save(out_path, "JPEG", quality=90)
                clean_image_watermarks_and_text(out_path)
                return out_path
    except Exception:
        pass
    return ""


def _resolve_story_news_image(art: dict, out_path: str) -> str:
    """Resolves a clean article photo from direct RSS image_url or article HTML/JSON-LD extraction."""
    img = _download_news_image(art.get("image_url", ""), out_path)
    if img:
        return img
    link = (art.get("link") or "").strip()
    if not link:
        return ""
    try:
        for media_url in extract_media_urls(link)[:3]:
            resolved = download_authentic_image(media_url, filename_prefix="news_orig")
            if resolved and os.path.exists(resolved):
                return resolved
    except Exception:
        pass
    return ""


def render_tamil_news_bulletin(stories_data: list[dict], out_video: str) -> str | None:
    """Renders the multi-story Tamil News Bulletin with Hyperframes + FFmpeg audio mux."""
    hf_dir = os.path.join(BASE_DIR, "news_hyperframes")
    if not (os.path.isdir(hf_dir) and shutil.which("npx") and stories_data):
        return None

    assets_dir = os.path.join(hf_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"

    # Concatenate all per-story voiceovers into one continuous audio track
    with tempfile.TemporaryDirectory(prefix="news_bulletin_") as tmp_dir:
        concat_list = os.path.join(tmp_dir, "audio_list.txt")
        combined_audio = os.path.join(tmp_dir, "bulletin_voice.mp3")
        cur_t = 0.0
        hf_stories = []

        with open(concat_list, "w", encoding="utf-8") as cf:
            for idx, st in enumerate(stories_data):
                cf.write(f"file '{st['voice_path']}'\n")
                seg_dur = max(3.5, float(st["duration"]))
                bg_rel = ""
                if st.get("bg_video") and os.path.exists(st["bg_video"]):
                    ext = os.path.splitext(st["bg_video"])[1].lower() or ".mp4"
                    dst_name = f"story_{idx}{ext}"
                    shutil.copyfile(st["bg_video"], os.path.join(assets_dir, dst_name))
                    bg_rel = f"./assets/{dst_name}"

                news_img_rel = ""
                if st.get("news_image") and os.path.exists(st["news_image"]):
                    img_dst = f"news_img_{idx}.jpg"
                    shutil.copyfile(st["news_image"], os.path.join(assets_dir, img_dst))
                    news_img_rel = f"./assets/{img_dst}"

                hf_stories.append({
                    "badge": CATEGORY_BADGES.get((st.get("category") or "breaking").lower(), "முக்கிய செய்தி"),
                    "headline": st["headline"],
                    "summary": st["summary"],
                    "bgVideo": bg_rel,
                    "newsImage": news_img_rel,
                    "isPoll": bool(st.get("is_poll")),
                    "pollQuestion": str(st.get("poll_question") or ""),
                    "start": round(cur_t, 2),
                    "end": round(cur_t + seg_dur, 2),
                })
                cur_t += seg_dur

        subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c:a", "libmp3lame", "-b:a", "192k", combined_audio],
            check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        total_dur = max(8.0, round(_ffprobe_dur(combined_audio) + 0.4, 2))
        if hf_stories:
            hf_stories[-1]["end"] = total_dur

        payload = {"duration": total_dur, "stories": hf_stories}
        with open(os.path.join(hf_dir, "reel_data.js"), "w", encoding="utf-8") as f:
            f.write("window.REEL_DATA = " + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n")

        index_html = os.path.join(hf_dir, "index.html")
        with open(index_html, "r", encoding="utf-8") as f:
            html_src = f.read()
        html_src = re.sub(r'data-duration="[^"]+"', f'data-duration="{total_dur:.2f}"', html_src, count=1)
        with open(index_html, "w", encoding="utf-8") as f:
            f.write(html_src)

        raw_hf_mp4 = os.path.join(tmp_dir, "hf_bulletin.mp4")
        print(f"📺 Rendering 2-Hour Tamil News Bulletin with Hyperframes ({total_dur:.1f}s, {len(hf_stories)} stories)...")
        subprocess.run(
            ["npx", "--yes", "hyperframes@0.10.58", "render", "--output", raw_hf_mp4],
            cwd=hf_dir, check=True, timeout=600
        )

        bg_tracks = sorted(glob.glob(os.path.join(BASE_DIR, "assets", "audio", "news_bg*.mp3")))
        chosen_bg = (bg_tracks[int(time.time()) % len(bg_tracks)] if bg_tracks else BG_AUDIO_PATH)
        if chosen_bg and os.path.exists(chosen_bg) and os.path.getsize(chosen_bg) > 50000:
            a_filter = (
                f"[1:a]volume=1.0,asplit=2[av1][av2];"
                f"[2:a]volume=0.07,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
                f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
                f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", combined_audio, "-stream_loop", "-1", "-i", chosen_bg,
                "-filter_complex", a_filter, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", combined_audio,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_video if (os.path.exists(out_video) and os.path.getsize(out_video) > 50000) else None


def run_tamil_news_bulletin(max_stories: int = 3, dry_run: bool = False) -> dict:
    prune_stale_media()
    if not dry_run:
        try:
            from upload_retry import process_pending_uploads
            process_pending_uploads("news", max_retries=1)
        except Exception:
            pass

    picked = collect_fresh_bulletin_stories(max_stories=max_stories)
    if not picked:
        print("Notice: No fresh breaking Tamil news stories available for this 2-hour bulletin.")
        return {"success": True, "skipped": True}

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    stories_data = []
    temp_files = []
    for idx, art in enumerate(picked):
        ai = process_story(art)
        hl = strip_channel_names(ai.get("reel_headline") or art.get("title", ""))
        # Keep each bulletin bite punchy (~22-35 words = 10-14s) so 4-5 stories fit in ~55-70s
        full_script = strip_channel_names(ai.get("voiceover_script") or hl)
        sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', full_script) if s.strip()]
        short_bite = " ".join(sents[:2]) if sents else full_script[:180]
        v_path, dur = generate_tamil_voiceover(short_bite)
        if not v_path or not os.path.exists(v_path):
            continue
        temp_files.append(v_path)
        broll = fetch_news_broll_videos(hl, summary=art.get("summary", ""), category=art.get("category", "breaking"), count=1)
        bg_vid = broll[0] if broll else ""
        if bg_vid:
            temp_files.append(bg_vid)
        raw_img_path = os.path.join(OUTPUT_DIR, f"news_orig_{int(time.time())}_{idx}.jpg")
        news_img = _resolve_story_news_image(art, raw_img_path)
        if news_img:
            temp_files.append(news_img)
        stories_data.append({
            "article": art,
            "category": art.get("category", "breaking"),
            "headline": hl,
            "summary": short_bite,
            "poll_question": ai.get("poll_question") or "",
            "voice_path": v_path,
            "duration": dur,
            "bg_video": bg_vid,
            "news_image": news_img,
        })

    if not stories_data:
        return {"success": False, "error": "Failed to synthesize bulletin stories."}

    first_story = stories_data[0]
    lead_img = first_story.get("news_image") or ""
    lead_poll = first_story.get("poll_question") or "இந்த செய்தி குறித்து உங்கள் கருத்து என்ன?"

    # 2.5-Second Story-Specific Opening Hook with Lead Story's clean photo at Frame 0
    teaser_text = f"அவசர செய்தி! {first_story['headline'][:72]} — உடனே பாருங்கள்."
    t_path, t_dur = generate_tamil_voiceover(teaser_text)
    if t_path and os.path.exists(t_path):
        temp_files.append(t_path)
        stories_data.insert(0, {
            "article": first_story["article"],
            "category": "breaking",
            "headline": first_story["headline"],
            "summary": teaser_text,
            "voice_path": t_path,
            "duration": max(2.2, min(3.4, float(t_dur or 2.4))),
            "bg_video": "",
            "news_image": lead_img,
        })

    # 3-Second Spoken + Story-Specific On-Screen Tamil Opinion-Poll Outro (1 = YES / 2 = NO + Share prompt)
    poll_text = f"{lead_poll} சரி என்றால் ஒன்று, தவறு என்றால் இரண்டு என கமெண்ட் செய்யுங்கள்! நண்பர்களுக்கும் Share செய்யுங்கள்!"
    p_path, p_dur = generate_tamil_voiceover(poll_text)
    if p_path and os.path.exists(p_path):
        temp_files.append(p_path)
        stories_data.append({
            "article": first_story["article"],
            "category": "breaking",
            "headline": lead_poll,
            "summary": poll_text,
            "voice_path": p_path,
            "duration": max(3.0, min(4.8, float(p_dur or 3.6))),
            "bg_video": "",
            "news_image": lead_img,
            "is_poll": True,
            "poll_question": lead_poll,
        })

    out_video = os.path.join(OUTPUT_DIR, f"tamil_news_bulletin_{int(time.time())}.mp4")
    rendered = render_tamil_news_bulletin(stories_data, out_video)

    if not rendered:
        for tf in temp_files:
            if os.path.exists(tf):
                try:
                    os.remove(tf)
                except Exception:
                    pass
        return {"success": False, "error": "Hyperframes bulletin render failed."}

    time_window = _get_bulletin_time_window()
    actual_stories = [
        s for s in stories_data
        if not s.get("is_poll") and s.get("summary") != teaser_text
    ] or stories_data
    main_headline = f"🔴 முக்கிய செய்திகள் ({time_window}) | {actual_stories[0]['headline'][:58]}"
    bullets = "\n".join(f"🔴 {i + 1}. {s['headline']}" for i, s in enumerate(actual_stories))
    poll_q = f"💬 {lead_poll} 1️⃣ சரி (YES)  அல்லது  2️⃣ தவறு (NO) என கமெண்ட் செய்யுங்கள்! ↗️ Share செய்யுங்கள் 👇"
    caption = (
        f"🔴 முக்கிய செய்திகள் ({time_window}) | செய்தி மையம் AI\n\n"
        f"{bullets}\n\n"
        f"{poll_q}\n\n"
        f"#TamilNews #SriLankaNews #BreakingNews #SeithiMaiyamAI #TamilReels"
    )

    if dry_run:
        for tf in temp_files:
            if os.path.exists(tf):
                try:
                    os.remove(tf)
                except Exception:
                    pass
        print(f"🧪 Bulletin dry-run complete! Saved: {rendered}")
        return {"success": True, "dry_run": True, "video_path": rendered}

    fb_res = publish_reel_to_facebook(video_path=rendered, headline=main_headline, caption=caption)
    if fb_res.get("success") and fb_res.get("video_id"):
        post_news_seed_comment(fb_res["video_id"], engagement_question=poll_q, headline=main_headline)
    else:
        try:
            from upload_retry import enqueue_failed_upload
            enqueue_failed_upload("news", "facebook", rendered, {"headline": main_headline, "caption": caption})
        except Exception:
            pass

    yt_res = None
    if ENABLE_YOUTUBE_NEWS_PUBLISH and is_youtube_configured("news"):
        yt_res = publish_news_to_youtube_shorts(video_path=rendered, headline=main_headline[:90], voice_script=caption, category="breaking")
        if yt_res and yt_res.get("success") and yt_res.get("video_id"):
            try:
                from youtube_comment_bot import post_youtube_seed_comment
                post_youtube_seed_comment(yt_res["video_id"], channel="news", headline=main_headline, engagement_question=poll_q)
            except Exception:
                pass
        elif yt_res and not (yt_res.get("skipped_quota") or yt_res.get("quota_exceeded")):
            try:
                from upload_retry import enqueue_failed_upload
                enqueue_failed_upload("news", "youtube", rendered, {"headline": main_headline[:90], "script": caption, "category": "breaking", "is_short": True})
            except Exception:
                pass

    protected = set()
    try:
        from upload_retry import get_protected_video_files
        protected = get_protected_video_files()
    except Exception:
        pass
    for tf in temp_files:
        if os.path.exists(tf):
            try:
                os.remove(tf)
            except Exception:
                pass

    if fb_res.get("success") or (yt_res and yt_res.get("success")):
        for s in actual_stories:
            art = s["article"]
            mark_article_seen(art.get("link", ""), art.get("title", ""), art.get("summary", ""))
            record_seen_topic(art.get("title", ""), art.get("link", ""))
        save_history({
            "id": f"bulletin_{int(time.time())}",
            "headline": main_headline,
            "category": "breaking",
            "link": first_story["article"].get("link", ""),
            "voice_script": " ".join(s["summary"] for s in actual_stories),
            "status": "Published (2h Bulletin)",
            "fb_video_id": fb_res.get("video_id"),
            "youtube_video_id": yt_res.get("video_id") if yt_res else None,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
        if os.path.exists(rendered) and os.path.basename(rendered) not in protected:
            try:
                os.remove(rendered)
            except Exception:
                pass
        try:
            from long_form_scheduler import should_post_long_form_now
            if should_post_long_form_now("news"):
                from long_form_pipeline import run_daily_news_long_form_cycle
                run_daily_news_long_form_cycle(auto_publish=True)
        except Exception as lf_err:
            print(f"Notice: Daily 16:9 news roundup notice: {lf_err}")
        return {"success": True, "fb": fb_res, "yt": yt_res}

    if os.path.exists(rendered) and os.path.basename(rendered) not in protected:
        try:
            os.remove(rendered)
        except Exception:
            pass
    return {"success": False, "error": fb_res.get("error", "Publish failed")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="2-Hour Tamil Breaking News Bulletin Publisher")
    parser.add_argument("--max-stories", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    res = run_tamil_news_bulletin(max_stories=args.max_stories, dry_run=args.dry_run)
    if not res.get("success"):
        raise SystemExit(1)
