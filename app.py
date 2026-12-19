import os
import time
import signal
import threading
import datetime
from flask import Flask, render_template, request, jsonify, send_from_directory
from config import (
    HOST, PORT, SECRET_KEY, OUTPUT_DIR, VOICE_NAME, FB_PAGE_ID, FB_ACCESS_TOKEN,
    GEMINI_API_KEY, NEWS_FEEDS, AUTO_POSTING_ENABLED,
    CHRISTIAN_PAGE_NAME, CHRISTIAN_FB_PAGE_ID, CHRISTIAN_FB_ACCESS_TOKEN,
    ENABLE_YOUTUBE_NEWS_PUBLISH
)
from youtube_publisher import is_news_youtube_configured, publish_news_to_youtube_shorts
from news_fetcher import fetch_latest_news
from pipeline import (
    create_ai_news_reel_for_article, create_ai_evergreen_reel, load_history,
    load_seen_articles, is_article_seen, load_rejected_articles, is_article_rejected,
    clear_old_pending_news
)
from fb_publisher import publish_reel_to_facebook, publish_christian_reel_to_facebook, is_page_blocked, clear_page_block
from scheduler import scheduler
from christian_scheduler import christian_scheduler
from christian_pipeline import load_christian_history, create_christian_reel
from christian_content_engine import CHRISTIAN_CATEGORIES

app = Flask(__name__, template_folder="templates")
app.secret_key = SECRET_KEY
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True


@app.before_request
def guard_local_post_origin():
    """Block cross-origin POST requests from external websites to protect localhost dashboard."""
    if request.method == "POST":
        origin = (request.headers.get("Origin") or request.headers.get("Referer") or "").strip()
        if origin and not (
            origin.startswith("http://127.0.0.1")
            or origin.startswith("http://localhost")
            or origin.startswith("https://127.0.0.1")
            or origin.startswith("https://localhost")
        ):
            return jsonify({"success": False, "error": "Cross-origin POST blocked."}), 403


@app.after_request
def disable_html_cache(response):
    """Ensure dashboard HTML reloads fresh after template updates."""
    if response.content_type and response.content_type.startswith("text/html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response

@app.route("/")
def index():
    history = load_history()
    return render_template("index.html", history=history, current_voice=VOICE_NAME, fb_connected=bool(FB_PAGE_ID), gemini_connected=bool(GEMINI_API_KEY))

@app.route("/api/system-status", methods=["GET"])
def api_system_status():
    history = load_history()
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    today_reels = [h for h in history if (h.get("timestamp") or "").startswith(today_str)]
    reels_today_count = len(today_reels)
    fb_published_today = sum(1 for h in today_reels if h.get("status") == "published")
    
    gemini_daily_limit = 1500
    gemini_used = reels_today_count
    gemini_remaining = max(0, gemini_daily_limit - gemini_used)

    fb_is_blocked, fb_rem_sec, fb_block_info = is_page_blocked(FB_PAGE_ID)
    fb_status_text = "Connected (Live)" if (FB_PAGE_ID and FB_ACCESS_TOKEN) else "Simulation Mode"
    if fb_is_blocked:
        fb_status_text = f"🛑 Error 368 Blocked (~{int(fb_rem_sec / 60)}m left)"

    status_data = {
        "success": True,
        "gemini": {
            "connected": bool(GEMINI_API_KEY),
            "model": "gemini-flash-latest",
            "tier": "Google AI Studio Free Tier",
            "status": "Online (Active)" if GEMINI_API_KEY else "Missing API Key",
            "daily_limit": gemini_daily_limit,
            "used_today": gemini_used,
            "remaining": gemini_remaining,
            "rpm_limit": 15,
            "tpm_limit": "1,000,000",
            "usage_percent": round((gemini_used / gemini_daily_limit) * 100, 2),
            "cost": "$0.00 (Free Quota)"
        },
        "facebook": {
            "connected": bool(FB_PAGE_ID and FB_ACCESS_TOKEN),
            "page_name": "செய்தி மையம்",
            "page_id": FB_PAGE_ID if FB_PAGE_ID else "Not Configured",
            "status": fb_status_text,
            "is_blocked": fb_is_blocked,
            "blocked_until_str": fb_block_info.get("blocked_until_str", ""),
            "remaining_seconds": fb_rem_sec,
            "block_reason": fb_block_info.get("reason", ""),
            "rate_limit": "200 calls / hour",
            "published_today": fb_published_today,
            "credits": "Unlimited Page Posting",
            "auto_comment": True
        },
        "voice": {
            "provider": "Microsoft Edge Neural TTS",
            "voice_name": VOICE_NAME,
            "display_name": "Anbu (அன்பு) - Singapore Male Anchor" if "Anbu" in VOICE_NAME else "Valluvar (வள்ளுவர்) - Male News Anchor",
            "status": "Active (High Fidelity)",
            "rate": "+0%",
            "pitch": "+0Hz",
            "credits": "Unlimited (100% Free Cloud Neural)",
            "usage_cost": "$0.00"
        },
        "engine": {
            "resolution": "1080×1920 (9:16 Vertical HD)",
            "active_feeds_count": len(NEWS_FEEDS),
            "sources": [f["name"] for f in NEWS_FEEDS],
            "audio_ducking": "FFmpeg sidechain ducking",
            "status": "Operational",
            "credits": "Unlimited (Local GPU/CPU Rendering)"
        },
        "stats": {
            "total_reels_generated": len(history),
            "reels_today": reels_today_count,
            "fb_published_today": fb_published_today
        },
        "youtube": {
            "configured": is_news_youtube_configured(),
            "enabled": bool(ENABLE_YOUTUBE_NEWS_PUBLISH),
            "privacy_status": os.getenv("NEWS_YOUTUBE_PRIVACY_STATUS") or os.getenv("YOUTUBE_PRIVACY_STATUS", "public")
        },
        "scheduler": scheduler.get_status()
    }
    return jsonify(status_data)

@app.route("/api/scheduler/status", methods=["GET"])
def api_scheduler_status():
    return jsonify({"success": True, "scheduler": scheduler.get_status()})

@app.route("/api/scheduler/toggle", methods=["POST"])
def api_scheduler_toggle():
    status = scheduler.get_status()
    if status["running"]:
        scheduler.stop()
    else:
        scheduler.start()
    return jsonify({"success": True, "scheduler": scheduler.get_status()})

@app.route("/api/scheduler/trigger", methods=["POST"])
def api_scheduler_trigger():
    scheduler.run_cycle_now()
    return jsonify({"success": True, "message": "Manual automation cycle triggered."})

@app.route("/api/scheduler/interval", methods=["POST"])
def api_scheduler_interval():
    data = request.get_json(silent=True) or {}
    minutes = int(data.get("interval_minutes", 30))
    scheduler.set_interval(minutes)
    return jsonify({"success": True, "scheduler": scheduler.get_status()})

@app.route("/api/server/stop", methods=["POST"])
def api_server_stop():
    """
    Safely shuts down the local Flask server and background automation.
    """
    def shutdown():
        time.sleep(0.5)
        try:
            scheduler.stop()
        except Exception:
            pass
        try:
            christian_scheduler.stop()
        except Exception:
            pass
        try:
            from heartbeat import stop_heartbeat_loop
            stop_heartbeat_loop()
        except Exception as e:
            print(f"Notice: Heartbeat handover error: {e}")
        print("🛑 Received Stop Server request from Web UI. Local process stopping, handing over to Cloud...")
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=shutdown, daemon=True).start()
    return jsonify({"success": True, "message": "Server process stopping..."})

@app.route("/api/news", methods=["GET"])
def api_news():
    """
    Fetches newly arrived news stories from RSS feeds:
    - Removes all old news: Only fresh, genuinely unseen stories appear in 'live_news'.
    - When a story is posted as a reel, it is removed from live feed and moved to 'posted_news'.
    - 'posted_news' displays strictly the last 10 posts with their headline and body of script.
    - All older posts are pruned from reels_history.json database, but prevented from ever being reposted.
    """
    try:
        seen = load_seen_articles()
        rejected = load_rejected_articles()
        raw_articles = fetch_latest_news(limit_per_feed=15)

        # Filter strictly for NEW, unseen incoming news that is NOT rejected
        live_news = []
        for art in raw_articles:
            if not is_article_seen(art, seen) and not is_article_rejected(art, rejected):
                art["is_posted"] = False
                live_news.append(art)
                if len(live_news) >= 10:
                    break

        # Load strictly the last 10 posted stories from history database
        history = load_history()[:10]
        posted_news = []
        for h in history:
            posted_news.append({
                "id": h.get("id"),
                "headline": h.get("headline"),
                "voice_script": h.get("voice_script"),
                "caption": h.get("caption", ""),
                "timestamp": h.get("timestamp"),
                "status": h.get("status", "Published to Facebook"),
                "source": h.get("source", "செய்தி மையம் AI"),
                "article_link": h.get("article_link"),
                "youtube_url": h.get("youtube_url"),
                "youtube_video_id": h.get("youtube_video_id")
            })

        return jsonify({
            "success": True,
            "live_news": live_news,
            "posted_news": posted_news,
            "rejected_news": rejected[:10],
            "all_posted": posted_news,
            "live_count": len(live_news),
            "posted_count": len(posted_news),
            "rejected_count": len(rejected)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/news/clear-pending", methods=["POST"])
def api_news_clear_pending():
    """
    Clears all old pending news articles from the current live feed
    by marking current feed items as seen and resetting rejected articles.
    """
    try:
        res = clear_old_pending_news()
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/create-reel", methods=["POST"])
def api_create_reel():
    data = request.get_json(silent=True) or {}
    auto_publish = data.get("auto_publish", True)
    publish_youtube = data.get("publish_youtube")
    article = {
        "title": (data.get("title") or "").strip(),
        "summary": (data.get("summary") or "").strip(),
        "category": (data.get("category") or "breaking").strip(),
        "link": (data.get("link") or "").strip(),
        "source": (data.get("source") or "செய்தி மையம் AI").strip(),
        "image_url": (data.get("image_url") or "").strip() or None
    }

    if not article["title"]:
        # Auto-pick freshest news article
        articles = fetch_latest_news(limit_per_feed=1)
        if not articles:
            return jsonify({"success": False, "error": "No breaking news stories found."}), 400
        article = articles[0]

    try:
        result = create_ai_news_reel_for_article(article, auto_publish=auto_publish, publish_to_youtube=publish_youtube)
        if result.get("success") and auto_publish:
            reel_info = result.get("reel", {})
            if (reel_info.get("status") or "").startswith("Published") or reel_info.get("fb_video_id") or reel_info.get("youtube_video_id"):
                scheduler.record_post_event(reel_info.get("headline", article.get("title", "")))
        return jsonify(result)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/publish-reel", methods=["POST"])
def api_publish_reel():
    data = request.get_json(silent=True) or {}
    video_file = os.path.basename((data.get("video_file") or "").strip())
    headline = data.get("headline", "முக்கிய செய்தி")
    caption = data.get("caption", "")
    article_link = data.get("article_link")
    question = data.get("question")
    publish_youtube = data.get("publish_youtube", False)

    if not video_file:
        return jsonify({"success": False, "error": "Missing video file parameter."}), 400

    video_path = os.path.join(OUTPUT_DIR, video_file)
    if not os.path.exists(video_path):
        return jsonify({"success": False, "error": f"Video file not found: {video_file}"}), 404

    res = publish_reel_to_facebook(
        video_path=video_path,
        headline=headline,
        caption=caption,
        article_link=article_link,
        engagement_question=question
    )

    yt_res = None
    if publish_youtube and is_news_youtube_configured():
        history = load_history()
        target_h = next((h for h in history if h.get("video_file") == video_file), {})
        v_script = target_h.get("voice_script", "")
        cat = target_h.get("category", "breaking")
        yt_res = publish_news_to_youtube_shorts(
            video_path=video_path,
            headline=headline,
            voice_script=v_script,
            category=cat,
            article_link=article_link
        )
        if yt_res.get("success"):
            res["youtube_url"] = yt_res.get("url")
            res["youtube_video_id"] = yt_res.get("video_id")

    if res.get("success") or (yt_res and yt_res.get("success")):
        scheduler.record_post_event(headline)
        history = load_history()
        for h in history:
            if h.get("video_file") == video_file:
                if res.get("success") and yt_res and yt_res.get("success"):
                    h["status"] = "Published to Facebook & YouTube Shorts"
                elif yt_res and yt_res.get("success"):
                    h["status"] = "Published to YouTube Shorts"
                else:
                    h["status"] = "Published to Facebook"
                if res.get("video_id"):
                    h["fb_video_id"] = res.get("video_id")
                    h["fb_reel_url"] = f"https://www.facebook.com/reel/{res.get('video_id')}/"
                if yt_res and yt_res.get("success"):
                    h["youtube_video_id"] = yt_res.get("video_id")
                    h["youtube_url"] = yt_res.get("url")
                from pipeline import save_history
                save_history(h)
                break

        try:
            if os.path.exists(video_path):
                os.remove(video_path)
                print(f"🗑️ Deleted published reel from disk: {video_path}")
        except Exception as ce:
            print(f"Notice: Video cleanup error: {ce}")

    return jsonify(res)

@app.route("/api/news/youtube/toggle", methods=["POST"])
def api_news_youtube_toggle():
    import config
    config.ENABLE_YOUTUBE_NEWS_PUBLISH = not config.ENABLE_YOUTUBE_NEWS_PUBLISH
    os.environ["ENABLE_YOUTUBE_NEWS_PUBLISH"] = "true" if config.ENABLE_YOUTUBE_NEWS_PUBLISH else "false"
    return jsonify({
        "success": True,
        "enabled": config.ENABLE_YOUTUBE_NEWS_PUBLISH,
        "configured": is_news_youtube_configured()
    })

@app.route("/api/history", methods=["GET"])
def api_history():
    return jsonify({"success": True, "history": load_history()})

@app.route("/api/evergreen/generate", methods=["POST"])
def api_evergreen_generate():
    """
    Triggers generation of an Evergreen Reel (History, GK, Science, or Story).
    """
    data = request.get_json(silent=True) or {}
    auto_publish = data.get("auto_publish", True)
    publish_youtube = data.get("publish_youtube")
    try:
        res = create_ai_evergreen_reel(auto_publish=auto_publish, publish_to_youtube=publish_youtube)
        if res.get("success") and auto_publish:
            reel_info = res.get("reel", {})
            if (reel_info.get("status") or "").startswith("Published") or reel_info.get("fb_video_id") or reel_info.get("youtube_video_id"):
                scheduler.record_post_event(reel_info.get("headline", ""))
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/christian/status", methods=["GET"])
def api_christian_status():
    """
    Returns live status for 'Jesus Hears You' devotional channel.
    """
    history = load_christian_history()
    today_str = datetime.date.today().strftime("%Y-%m-%d")
    today_reels = [h for h in history if (h.get("timestamp") or "").startswith(today_str)]

    chr_is_blocked, chr_rem_sec, chr_block_info = is_page_blocked(CHRISTIAN_FB_PAGE_ID)
    chr_status_text = "Connected (Live)" if (CHRISTIAN_FB_PAGE_ID and CHRISTIAN_FB_ACCESS_TOKEN) else "Simulation Mode"
    if chr_is_blocked:
        chr_status_text = f"🛑 Error 368 Blocked (~{int(chr_rem_sec / 60)}m left)"

    return jsonify({
        "success": True,
        "page_name": CHRISTIAN_PAGE_NAME,
        "facebook": {
            "connected": bool(CHRISTIAN_FB_PAGE_ID and CHRISTIAN_FB_ACCESS_TOKEN),
            "page_id": CHRISTIAN_FB_PAGE_ID if CHRISTIAN_FB_PAGE_ID else "Not Configured (Simulation Mode)",
            "page_name": CHRISTIAN_PAGE_NAME,
            "status": chr_status_text,
            "is_blocked": chr_is_blocked,
            "blocked_until_str": chr_block_info.get("blocked_until_str", ""),
            "remaining_seconds": chr_rem_sec,
            "block_reason": chr_block_info.get("reason", "")
        },
        "scheduler": christian_scheduler.get_status(),
        "categories": CHRISTIAN_CATEGORIES,
        "total_history_count": len(history),
        "today_posts_count": len(today_reels),
        "youtube": {
            "configured": bool(os.getenv("YOUTUBE_CLIENT_ID") and os.getenv("YOUTUBE_REFRESH_TOKEN")),
            "enabled": bool(os.getenv("ENABLE_YOUTUBE_CHRISTIAN_PUBLISH", "false").lower() in ("true", "1", "yes")),
            "privacy_status": os.getenv("YOUTUBE_PRIVACY_STATUS", "public")
        }
    })

@app.route("/api/facebook/clear-block", methods=["POST"])
def api_facebook_clear_block():
    """
    Manually clears an Error 368 temporary block for a page.
    """
    data = request.get_json(silent=True) or {}
    target_page = data.get("page_id")
    if not target_page:
        target_page = FB_PAGE_ID
    clear_page_block(target_page)
    if CHRISTIAN_FB_PAGE_ID and str(target_page) == str(CHRISTIAN_FB_PAGE_ID):
        clear_page_block(CHRISTIAN_FB_PAGE_ID)
    return jsonify({"success": True, "message": f"Block cleared for page {target_page}."})

@app.route("/api/christian/categories", methods=["GET"])
def api_christian_categories():
    return jsonify({"success": True, "categories": CHRISTIAN_CATEGORIES})

@app.route("/api/christian/history", methods=["GET"])
def api_christian_history():
    return jsonify({"success": True, "history": load_christian_history()})

@app.route("/api/christian/generate", methods=["POST"])
def api_christian_generate():
    """
    Triggers generation of a devotional reel for 'Jesus Hears You'.
    Accepts JSON: { "category": "promise"|"wisdom"|"parable"|"mystery"|"prayer"|"auto", "auto_publish": false, "publish_youtube": false, "title": "", "verse": "", "script": "" }
    """
    data = request.get_json(silent=True) or {}
    category = data.get("category", "auto")
    auto_publish = data.get("auto_publish", False)
    publish_youtube = data.get("publish_youtube", False)

    custom_story = None
    title = (data.get("title") or "").strip()
    script = (data.get("script") or "").strip()
    verse = (data.get("verse") or "").strip()
    if title and script:
        custom_story = {
            "headline": title,
            "verse_reference": verse or "Bible Inspiration",
            "script": script,
            "voiceover_script": script
        }

    try:
        res = create_christian_reel(
            category_id=category,
            auto_publish=auto_publish,
            custom_story=custom_story,
            publish_to_youtube=publish_youtube
        )
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/christian/publish", methods=["POST"])
def api_christian_publish():
    """
    Publishes a previously generated 'Jesus Hears You' devotional reel to Facebook and/or YouTube Shorts.
    """
    data = request.get_json(silent=True) or {}
    video_file = os.path.basename((data.get("video_file") or "").strip())
    headline = data.get("headline", "")
    caption = data.get("caption", "").strip()
    publish_youtube = data.get("publish_youtube", False)

    if not video_file:
        return jsonify({"success": False, "error": "Missing video file parameter."}), 400

    history = load_christian_history()
    target_record = None
    for h in history:
        if h.get("video_file") == video_file:
            target_record = h
            if not caption:
                caption = h.get("caption", "").strip()
                if not caption:
                    from christian_content_engine import format_christian_caption, get_category_by_id
                    cat_info = get_category_by_id(h.get("category_id"))
                    caption = format_christian_caption(h, cat_info)
            break

    video_path = os.path.join(OUTPUT_DIR, video_file)
    if not os.path.exists(video_path):
        return jsonify({"success": False, "error": f"Video file not found: {video_file}"}), 404

    # 1. Publish to Facebook
    res = publish_christian_reel_to_facebook(
        video_path=video_path,
        headline=headline,
        caption=caption
    )

    # 2. Optionally publish to YouTube Shorts
    yt_res = None
    if publish_youtube:
        from youtube_publisher import publish_to_youtube_shorts, is_youtube_configured
        if is_youtube_configured():
            script_text = target_record.get("script", "") if target_record else ""
            verse_ref = target_record.get("verse_reference", "") if target_record else ""
            yt_res = publish_to_youtube_shorts(
                video_path=video_path,
                headline=headline,
                script=script_text,
                verse_reference=verse_ref
            )
            if yt_res.get("success"):
                res["youtube_url"] = yt_res.get("url")
                res["youtube_video_id"] = yt_res.get("video_id")

    if res.get("success") or (yt_res and yt_res.get("success")):
        try:
            vid_id = res.get("video_id")
            for h in history:
                if h.get("video_file") == video_file:
                    if res.get("success") and yt_res and yt_res.get("success"):
                        h["status"] = "Published to Facebook & YouTube Shorts"
                    elif yt_res and yt_res.get("success"):
                        h["status"] = "Published to YouTube Shorts"
                    else:
                        h["status"] = "Published to Facebook"

                    if vid_id:
                        h["fb_video_id"] = vid_id
                        h["fb_reel_url"] = f"https://www.facebook.com/reel/{vid_id}/"
                    if yt_res and yt_res.get("success"):
                        h["youtube_video_id"] = yt_res.get("video_id")
                        h["youtube_url"] = yt_res.get("url")

                    from christian_pipeline import save_christian_history
                    save_christian_history(h)

                    # Also update christian_seen_verses.json permanent registry
                    from christian_content_engine import record_used_christian_content
                    record_used_christian_content(
                        verse_ref=h.get("verse_reference"),
                        headline=h.get("headline"),
                        topic_id=h.get("topic_id"),
                        category=h.get("category_id"),
                        fb_video_id=vid_id
                    )
                    break
            if os.path.exists(video_path):
                os.remove(video_path)
                print(f"🗑️ Deleted published devotional reel: {video_path}")
        except Exception as ce:
            print(f"Notice: Devotional cleanup notice: {ce}")

    return jsonify(res)

@app.route("/api/christian/youtube/toggle", methods=["POST"])
def api_christian_youtube_toggle():
    import config
    config.ENABLE_YOUTUBE_CHRISTIAN_PUBLISH = not config.ENABLE_YOUTUBE_CHRISTIAN_PUBLISH
    os.environ["ENABLE_YOUTUBE_CHRISTIAN_PUBLISH"] = "true" if config.ENABLE_YOUTUBE_CHRISTIAN_PUBLISH else "false"
    from youtube_publisher import is_youtube_configured
    return jsonify({
        "success": True,
        "enabled": config.ENABLE_YOUTUBE_CHRISTIAN_PUBLISH,
        "configured": is_youtube_configured()
    })

@app.route("/api/christian/scheduler/toggle", methods=["POST"])
def api_christian_scheduler_toggle():
    status = christian_scheduler.get_status()
    if status["running"]:
        christian_scheduler.stop()
    else:
        christian_scheduler.start()
    return jsonify({"success": True, "scheduler": christian_scheduler.get_status()})

@app.route("/api/christian/scheduler/trigger", methods=["POST"])
def api_christian_scheduler_trigger():
    data = request.get_json(silent=True) or {}
    cat = data.get("category", "auto")
    res = christian_scheduler.run_cycle_now(category_id=cat, auto_publish=True)
    return jsonify(res)

@app.route("/api/christian/comments/sync", methods=["POST"])
def api_christian_comments_sync():
    """
    Triggers automated AI scan and response to Facebook Reel comments.
    """
    from fb_comment_bot import run_christian_comment_reply_cycle
    data = request.get_json(silent=True) or {}
    send_dms = data.get("send_private_dms", False)
    try:
        res = run_christian_comment_reply_cycle(send_private_dms=send_dms)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/christian/comments/history", methods=["GET"])
def api_christian_comments_history():
    """
    Returns history of comments replied to by AI.
    """
    from fb_comment_bot import load_replied_comments
    return jsonify({"success": True, "data": load_replied_comments()})

@app.route("/api/youtube/comments/sync", methods=["POST"])
def api_youtube_comments_sync():
    """
    Triggers automated AI scan and response to YouTube Shorts comments.
    """
    from youtube_comment_bot import run_youtube_comment_reply_cycle
    data = request.get_json(silent=True) or {}
    channel = data.get("channel", "christian")
    try:
        res = run_youtube_comment_reply_cycle(channel=channel)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/youtube/comments/history", methods=["GET"])
def api_youtube_comments_history():
    """
    Returns history of comments replied to by AI on YouTube.
    """
    from youtube_comment_bot import get_youtube_comments_history
    return jsonify({"success": True, "data": get_youtube_comments_history()})

@app.route("/api/long-form/status", methods=["GET"])
def api_long_form_status():
    from long_form_scheduler import load_long_form_state, get_today_target_time
    state = load_long_form_state()
    return jsonify({
        "success": True,
        "window": "09:15 AM - 04:45 PM IST",
        "christian": {
            "target_time": get_today_target_time("christian").strftime("%I:%M %p"),
            **(state.get("christian") or {})
        },
        "news": {
            "target_time": get_today_target_time("news").strftime("%I:%M %p"),
            **(state.get("news") or {})
        },
    })

@app.route("/api/long-form/trigger", methods=["POST"])
def api_long_form_trigger():
    data = request.get_json(silent=True) or {}
    channel = data.get("channel", "christian")
    auto_publish = bool(data.get("auto_publish", True))
    from long_form_pipeline import run_daily_christian_long_form_cycle, run_daily_news_long_form_cycle
    try:
        if channel == "news":
            res = run_daily_news_long_form_cycle(auto_publish=auto_publish)
        else:
            res = run_daily_christian_long_form_cycle(auto_publish=auto_publish)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/media/<path:filename>")
def serve_media(filename):
    return send_from_directory(OUTPUT_DIR, filename)


if __name__ == "__main__":
    from heartbeat import start_heartbeat_loop
    start_heartbeat_loop()
    # On local server start, purge all old pending news and baseline current feeds
    try:
        clear_old_pending_news()
    except Exception as e:
        print(f"⚠️ Notice: News backlog cleanup on startup encountered an issue: {e}")
    if AUTO_POSTING_ENABLED:
        scheduler.start()
        christian_scheduler.start()
    print(f"🚀 Starting AI Tamil News Reels Studio on http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, debug=False)
