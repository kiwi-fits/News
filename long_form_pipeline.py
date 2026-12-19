"""Daily 16:9 long-form video pipelines for Christian Devotionals and Tamil News Roundups."""

import glob
import os
import random
from config import (
    BASE_DIR,
    OUTPUT_DIR,
    BG_AUDIO_PATH,
    CHRISTIAN_BG_AUDIO_PATH,
    ENABLE_YOUTUBE_CHRISTIAN_PUBLISH,
    ENABLE_YOUTUBE_NEWS_PUBLISH,
)
from long_form_composer import compose_long_form_video, create_long_form_thumbnail
from long_form_scheduler import load_long_form_state, mark_long_form_posted


def get_rotating_christian_bg_audio() -> str:
    """Rotate across all christian_bg*.mp3 tracks in assets/audio/."""
    audio_dir = os.path.join(BASE_DIR, "assets", "audio")
    tracks = sorted(glob.glob(os.path.join(audio_dir, "christian_bg*.mp3")))
    if tracks:
        return random.choice(tracks)
    if os.path.exists(CHRISTIAN_BG_AUDIO_PATH):
        return CHRISTIAN_BG_AUDIO_PATH
    return os.path.join(audio_dir, "news_bg.mp3")


def run_daily_christian_long_form_cycle(auto_publish: bool = True) -> dict:
    """Generate and optionally publish a 16:9 daily Christian reflection & prayer video."""
    from christian_content_engine import generate_christian_story, fetch_christian_visual
    from voice_generator import generate_english_voiceover
    from fb_publisher import publish_christian_reel_to_facebook
    from youtube_publisher import is_youtube_configured, publish_to_youtube_shorts, set_youtube_thumbnail

    categories = ["promise", "wisdom", "prayer"]
    segments = []
    visuals = []
    verses = []
    headlines = []

    for idx, cat_id in enumerate(categories):
        story = generate_christian_story(cat_id)
        if not story:
            continue
        txt = (story.get("voiceover_script") or story.get("english_script") or "").strip()
        if txt:
            segments.append(txt)
        hl = (story.get("headline") or "").strip()
        if hl:
            headlines.append(hl)
        vref = story.get("verse_reference", "").strip()
        if vref:
            verses.append(vref)
        vis = fetch_christian_visual(
            visual_prompt="",
            category_id=cat_id,
            scene_idx=idx,
            headline=hl,
            verse_reference=vref,
            script_text=txt,
        )
        if vis and os.path.exists(vis):
            visuals.append(vis)

    if not segments or not visuals:
        return {"success": False, "error": "Could not assemble long-form Christian segments or visuals."}

    full_script = (
        "Welcome to your daily moment of peace with Jesus Hears You. "
        + "  ".join(segments)
        + "  Amen. Share this blessing with someone who needs God's peace today."
    )
    voice_path, duration, word_timings = generate_english_voiceover(full_script, return_timings=True)
    if not voice_path or duration <= 0:
        return {"success": False, "error": "Long-form Christian voiceover synthesis failed."}

    video_path = compose_long_form_video(
        visual_paths=visuals,
        voice_audio_path=voice_path,
        total_duration=duration + 1.0,
        bg_music_path=get_rotating_christian_bg_audio(),
        subtitles=word_timings,
    )
    if not video_path:
        return {"success": False, "error": "16:9 Christian video rendering failed."}

    verse_summary = ", ".join(verses[:3]) if verses else "Daily Scripture"
    lead_hl = headlines[0] if headlines else "God's Promises For Today"
    headline = f"{lead_hl[:62]} ({verse_summary[:28]})" if verses else lead_hl[:92]
    caption = (
        f"✝️ {headline} ({verse_summary})\n\n"
        "Take a quiet moment today to rest in God's promises. "
        "Type AMEN in the comments and share with someone who needs encouragement.\n\n"
        "#JesusHearsYou #DailyPrayer #BibleReflection #Christian #Faith"
    )

    fb_res = yt_res = None
    if auto_publish:
        fb_res = publish_christian_reel_to_facebook(video_path=video_path, headline=headline, caption=caption)
        if ENABLE_YOUTUBE_CHRISTIAN_PUBLISH and is_youtube_configured("christian"):
            yt_res = publish_to_youtube_shorts(
                video_path=video_path,
                headline=headline,
                script=full_script,
                verse_reference=verse_summary,
                is_short=False,
            )
            if yt_res and yt_res.get("success") and yt_res.get("video_id"):
                thumb = create_long_form_thumbnail(visuals[0], headline, badge_text="JESUS HEARS YOU")
                if thumb:
                    set_youtube_thumbnail(yt_res["video_id"], thumb, channel="christian")
        if (fb_res and fb_res.get("success")) or (yt_res and yt_res.get("success")):
            fb_url = f"https://www.facebook.com/{fb_res['video_id']}" if fb_res and fb_res.get("video_id") else None
            yt_url = yt_res.get("url") if yt_res and yt_res.get("success") else None
            mark_long_form_posted(video_path, channel="christian", fb_url=fb_url, yt_url=yt_url)
    return {"success": True, "video_path": video_path, "fb_res": fb_res, "yt_res": yt_res}


def run_daily_news_long_form_cycle(auto_publish: bool = True) -> dict:
    """Generate and optionally publish a 16:9 Tamil daily news roundup from un-recapped stories."""
    from pipeline import load_history
    from media_extractor import extract_media_urls, download_authentic_image
    from wikimedia_fetcher import fetch_wikimedia_news_image
    from voice_generator import generate_tamil_voiceover
    from fb_publisher import publish_reel_to_facebook
    from youtube_publisher import is_news_youtube_configured, publish_news_to_youtube_shorts, set_youtube_thumbnail

    state = load_long_form_state().get("news", {})
    used_ids = set(state.get("used_recap_ids", []))
    candidates = [
        h for h in load_history()
        if str(h.get("id", "")) not in used_ids and (h.get("voice_script") or h.get("headline"))
    ][:4]

    if not candidates:
        return {"success": False, "error": "No fresh stories available for daily 16:9 news roundup."}

    script_parts = ["வணக்கம், இன்றைய முக்கிய செய்திகளின் முழுத் தொகுப்பைப் பார்க்கலாம்."]
    visuals = []
    recapped_ids = []

    for item in candidates:
        recapped_ids.append(str(item.get("id", "")))
        headline = (item.get("headline") or "").strip()
        summary = (item.get("voice_script") or headline).strip()
        script_parts.append(summary)

        vis = item.get("visual_file") or ""
        if isinstance(vis, (list, tuple)):
            vis = next((str(v) for v in vis if v), "")
        if vis and not os.path.isabs(vis):
            vis = os.path.join(OUTPUT_DIR, os.path.basename(vis))
        if not (vis and os.path.exists(vis)):
            link = item.get("link") or ""
            if link:
                for u in extract_media_urls(link)[:2]:
                    vis = download_authentic_image(u)
                    if vis:
                        break
        if not (vis and os.path.exists(vis)):
            vis = fetch_wikimedia_news_image(headline[:60], OUTPUT_DIR)
        if vis and os.path.exists(vis):
            visuals.append(vis)

    if not visuals:
        return {"success": False, "error": "No visual assets resolved for 16:9 news roundup."}

    full_script = "  ".join(script_parts)
    voice_path, duration, word_timings = generate_tamil_voiceover(full_script, return_timings=True)
    if not voice_path or duration <= 0:
        return {"success": False, "error": "Long-form Tamil news voiceover synthesis failed."}

    video_path = compose_long_form_video(
        visual_paths=visuals,
        voice_audio_path=voice_path,
        total_duration=duration + 1.0,
        bg_music_path=BG_AUDIO_PATH if os.path.exists(BG_AUDIO_PATH) else None,
        subtitles=word_timings,
    )
    if not video_path:
        return {"success": False, "error": "16:9 Tamil news roundup rendering failed."}

    lead_news = (candidates[0].get("headline") or "").strip()[:52]
    headline = f"{lead_news} & இன்றைய முக்கிய செய்திகள்" if lead_news else "இன்றைய முக்கிய செய்திகள் — முழுத் தொகுப்பு"
    bullets = "\n".join(f"• {c.get('headline', '')}" for c in candidates if c.get("headline"))
    caption = (
        f"🔴 {headline}\n\n{bullets}\n\n"
        "🔔 உடனுக்குடன் செய்திகளை அறிய எமது பக்கத்தை Follow செய்யுங்கள்!\n"
        "#TamilNews #DailyNewsRoundup #SriLankaNews #BreakingNews"
    )

    fb_res = yt_res = None
    if auto_publish:
        fb_res = publish_reel_to_facebook(video_path=video_path, headline=headline, caption=caption)
        if ENABLE_YOUTUBE_NEWS_PUBLISH and is_news_youtube_configured():
            yt_res = publish_news_to_youtube_shorts(
                video_path=video_path,
                headline=headline,
                voice_script=full_script,
                is_short=False,
            )
            if yt_res and yt_res.get("success") and yt_res.get("video_id"):
                thumb = create_long_form_thumbnail(visuals[0], headline, badge_text="TAMIL NEWS ROUNDUP")
                if thumb:
                    set_youtube_thumbnail(yt_res["video_id"], thumb, channel="news")
        if (fb_res and fb_res.get("success")) or (yt_res and yt_res.get("success")):
            fb_url = f"https://www.facebook.com/{fb_res['video_id']}" if fb_res and fb_res.get("video_id") else None
            yt_url = yt_res.get("url") if yt_res and yt_res.get("success") else None
            mark_long_form_posted(video_path, channel="news", used_ids=recapped_ids, fb_url=fb_url, yt_url=yt_url)
    return {"success": True, "video_path": video_path, "fb_res": fb_res, "yt_res": yt_res}
