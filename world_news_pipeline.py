import os
import json
import time
import datetime
from config import (
    OUTPUT_DIR, WORLD_HISTORY_FILE, WORLD_DAILY_TARGET,
    WORLD_FB_PAGE_ID, WORLD_FB_ACCESS_TOKEN, ENABLE_WORLD_FB_PUBLISH
)
from world_news_engine import (
    fetch_latest_world_news, fetch_world_article_full_text,
    rewrite_world_news_with_gemini, generate_world_voice_with_subtitles,
    is_world_article_seen, mark_world_article_seen,
    is_world_rejected, record_world_rejected
)
from media_extractor import (
    extract_media_urls, download_authentic_image,
    download_authentic_video, create_ambient_vertical_canvas
)
from world_news_composer import compose_world_news_reel
from fb_publisher import publish_reel_to_facebook


def load_world_history():
    if os.path.exists(WORLD_HISTORY_FILE):
        try:
            with open(WORLD_HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_world_history(item):
    history = load_world_history()
    history.insert(0, item)
    history = history[:50]
    with open(WORLD_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def get_today_world_post_count():
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    count = 0
    for item in load_world_history():
        ts = str(item.get("timestamp", ""))
        st = str(item.get("status", ""))
        if ts.startswith(today_str) and "Published" in st:
            count += 1
    return count


def create_world_news_reel_for_article(article, auto_publish=True):
    """
    Executes the full International World News Reel pipeline for an English article:
    1. Extracts & blurs logos/watermarks on authentic news photos/video
    2. Rewrites into BBC/Reuters-style English broadcast script via Gemini
    3. Synthesizes English neural voiceover + word timestamps
    4. Renders 9:16 International Broadcast Reel (Midnight Navy & Electric Cyan theme)
    5. Optionally publishes directly to the World News Facebook Page
    """
    raw_title = article.get("title", "").strip()
    link = article.get("link", "").strip()
    category = article.get("category", "world")
    source_name = article.get("source", "World Desk")

    print(f"\n🌍 Starting World News Reel Pipeline for: {raw_title[:65]}...")

    # Step 1: Extract Authentic Media
    media_info = extract_media_urls(link)
    video_url = media_info.get("video_url")
    candidate_image_urls = media_info.get("image_urls") or []
    if not candidate_image_urls and media_info.get("image_url"):
        candidate_image_urls = [media_info.get("image_url")]
    if not candidate_image_urls and article.get("image_url"):
        candidate_image_urls = [article.get("image_url")]

    visual_path = None
    media_type = "none"

    if video_url:
        dl_vid = download_authentic_video(video_url, filename_prefix="world_vid")
        if dl_vid and os.path.exists(dl_vid):
            visual_path = dl_vid
            media_type = "authentic_video"

    if not visual_path and candidate_image_urls:
        canvases = []
        for idx, img_u in enumerate(candidate_image_urls[:4]):
            try:
                img_path = download_authentic_image(img_u, filename_prefix=f"world_img_{idx}")
                if img_path and os.path.exists(img_path):
                    canvas_path = os.path.join(OUTPUT_DIR, f"world_canvas_{int(time.time())}_{idx}.jpg")
                    create_ambient_vertical_canvas(img_path, canvas_path)
                    if os.path.exists(canvas_path):
                        canvases.append(canvas_path)
            except Exception as e:
                print(f"Notice: World image [{idx}]: {e}")
        if canvases:
            visual_path = canvases if len(canvases) > 1 else canvases[0]
            media_type = f"{len(canvases)}_photos"

    if not visual_path:
        print(f"⏭️ Skipping '{raw_title[:50]}...' — no authentic photo/video available.")
        record_world_rejected(article, reason="NO_AUTHENTIC_MEDIA")
        return {"success": False, "reason": "NO_AUTHENTIC_MEDIA", "error": "No authentic news media found."}

    # Step 2: Gemini International Scriptwriting
    full_text = fetch_world_article_full_text(link) or article.get("summary") or raw_title
    ai_res = rewrite_world_news_with_gemini(raw_title, full_text, category=category, source_name=source_name)
    headline = ai_res.get("headline", raw_title[:68])
    voice_script = ai_res.get("voiceover_script", "")
    question = ai_res.get("engagement_question", "")
    caption = ai_res.get("caption", f"🌍 {headline}\n\n#WorldNews #GlobalNews #Reels")

    # Step 3: English Neural Voiceover
    voice_path, voice_duration, subtitles = generate_world_voice_with_subtitles(voice_script)
    if not voice_path or voice_duration < 3.0:
        return {"success": False, "error": "World News TTS voiceover failed."}

    # Step 4: Render International Broadcast 9:16 Video
    video_path = compose_world_news_reel(
        visual_path=visual_path,
        voice_audio_path=voice_path,
        voice_duration=voice_duration,
        headline=headline,
        category=category,
        source_name=source_name,
        subtitles=subtitles
    )
    if not video_path or not os.path.exists(video_path):
        return {"success": False, "error": "FFmpeg World News rendering failed."}

    item = {
        "id": f"world_{int(time.time())}",
        "headline": headline,
        "voice_script": voice_script,
        "question": question,
        "caption": caption,
        "video_file": os.path.basename(video_path),
        "video_path": video_path,
        "category": category,
        "source": source_name,
        "article_link": link,
        "media_type": media_type,
        "duration": round(voice_duration, 2),
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": "Generated (Draft)"
    }

    # Step 5: Publish to World News Facebook Page
    if auto_publish and ENABLE_WORLD_FB_PUBLISH:
        fb_res = publish_reel_to_facebook(
            video_path=video_path,
            headline=headline,
            caption=caption,
            article_link=link,
            engagement_question=question,
            page_id=WORLD_FB_PAGE_ID,
            access_token=WORLD_FB_ACCESS_TOKEN
        )
        if fb_res.get("success"):
            if fb_res.get("simulated"):
                item["status"] = "Generated (World FB Credentials Pending)"
            else:
                vid_id = fb_res.get("video_id")
                item["status"] = "Published to Facebook"
                item["fb_video_id"] = vid_id
                item["fb_reel_url"] = f"https://www.facebook.com/reel/{vid_id}/"
        else:
            item["status"] = "Upload Failed"
            item["error"] = fb_res.get("error")

    mark_world_article_seen(link, raw_title)
    save_world_history(item)
    return {"success": True, "reel": item}


def run_automated_world_news_cycle(auto_publish=True, force=False):
    """
    Executes one automated World News scan cycle:
    - Enforces English multi-source deduplication
    - Picks freshest unseen story with authentic visuals
    - Generates & publishes International Broadcast 9:16 Reel
    """
    today_count = get_today_world_post_count()
    if auto_publish and not force and WORLD_DAILY_TARGET > 0 and today_count >= WORLD_DAILY_TARGET:
        return {
            "success": True,
            "processed": False,
            "message": f"World News daily target reached ({today_count}/{WORLD_DAILY_TARGET})."
        }

    seen = load_world_history()
    stories = fetch_latest_world_news(limit_per_feed=8)
    for art in stories:
        if is_world_article_seen(art) or is_world_rejected(art):
            continue
        res = create_world_news_reel_for_article(art, auto_publish=auto_publish)
        if res.get("success"):
            return {"success": True, "processed": True, "reel": res.get("reel")}
        elif res.get("reason") == "NO_AUTHENTIC_MEDIA":
            continue
        else:
            return {"success": False, "processed": False, "error": res.get("error")}

    return {"success": True, "processed": False, "message": "No new unseen World News stories available right now."}
