"""Persistent retry queue for failed Facebook / YouTube uploads (e.g. Error 368 or timeouts)."""

import json
import os
import time
from config import BASE_DIR, CHRISTIAN_FB_PAGE_ID, FB_PAGE_ID, WEALTH_FB_PAGE_ID

QUEUE_FILE = os.path.join(BASE_DIR, "pending_uploads.json")
MAX_QUEUE_ITEMS = 15
MAX_ATTEMPTS = 5


def _load_queue() -> list[dict]:
    if os.path.exists(QUEUE_FILE):
        try:
            with open(QUEUE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            pass
    return []


def _save_queue(items: list[dict]) -> None:
    try:
        with open(QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump(items[:MAX_QUEUE_ITEMS], f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"Notice: Failed to save pending upload queue: {e}")


def get_protected_video_files() -> set[str]:
    """Return basenames of videos waiting for retry so prune_stale_media preserves them."""
    return {
        os.path.basename(it["video_path"])
        for it in _load_queue()
        if it.get("video_path")
    }


def enqueue_failed_upload(channel: str, platform: str, video_path: str, metadata: dict) -> None:
    """Queue a rendered video for retry instead of discarding it and re-generating later."""
    if not video_path or not os.path.exists(video_path):
        return
    queue = _load_queue()
    for it in queue:
        if it.get("video_path") == video_path and it.get("platform") == platform:
            return
    queue.append({
        "channel": channel,
        "platform": platform,
        "video_path": video_path,
        "metadata": metadata or {},
        "attempts": 0,
        "queued_at": int(time.time()),
    })
    _save_queue(queue[-MAX_QUEUE_ITEMS:])
    print(f"📥 Queued failed {channel}/{platform} upload for retry: {os.path.basename(video_path)}")


def process_pending_uploads(channel: str | None = None, max_retries: int = 1) -> int:
    """Retry queued uploads when platform cooldown allows. Returns count of recovered uploads."""
    queue = _load_queue()
    if not queue:
        return 0

    from fb_publisher import is_page_blocked, publish_christian_reel_to_facebook, publish_reel_to_facebook
    from wealth_pipeline import publish_wealth_reel_to_facebook
    from youtube_publisher import (
        publish_to_youtube_shorts,
        publish_news_to_youtube_shorts,
        publish_wealth_to_youtube_shorts,
    )

    page_map = {"christian": CHRISTIAN_FB_PAGE_ID, "wealth": WEALTH_FB_PAGE_ID, "news": FB_PAGE_ID}
    kept = []
    recovered = 0
    tried = 0

    for item in queue:
        vpath = item.get("video_path", "")
        if not vpath or not os.path.exists(vpath) or item.get("attempts", 0) >= MAX_ATTEMPTS:
            continue

        ch = item.get("channel", "christian")
        plat = item.get("platform", "facebook")
        if (channel and ch != channel) or tried >= max_retries:
            kept.append(item)
            continue

        if plat == "facebook":
            blocked, _, _ = is_page_blocked(page_map.get(ch, FB_PAGE_ID))
            if blocked:
                kept.append(item)
                continue

        tried += 1
        item["attempts"] = item.get("attempts", 0) + 1
        meta = item.get("metadata") or {}
        ok = False
        try:
            if plat == "facebook":
                if ch == "christian":
                    res = publish_christian_reel_to_facebook(vpath, meta.get("headline", ""), meta.get("caption", ""))
                elif ch == "wealth":
                    res = publish_wealth_reel_to_facebook(vpath, meta.get("caption", ""), meta.get("seed_comment", ""))
                else:
                    res = publish_reel_to_facebook(vpath, meta.get("headline", ""), meta.get("caption", ""))
                ok = bool(res and res.get("success"))
            elif plat == "youtube":
                if ch == "christian":
                    res = publish_to_youtube_shorts(
                        vpath, meta.get("headline", ""), script=meta.get("script", ""),
                        verse_reference=meta.get("verse_reference", ""),
                        is_short=meta.get("is_short", True),
                    )
                elif ch == "wealth":
                    res = publish_wealth_to_youtube_shorts(
                        vpath, meta.get("headline", ""), caption=meta.get("caption", ""),
                        is_short=meta.get("is_short", True),
                    )
                else:
                    res = publish_news_to_youtube_shorts(
                        vpath, meta.get("headline", ""), voice_script=meta.get("script", ""),
                        category=meta.get("category", "breaking"),
                        is_short=meta.get("is_short", True),
                    )
                ok = bool(res and res.get("success"))
        except Exception as e:
            print(f"Notice: Retry upload failed for {os.path.basename(vpath)}: {e}")

        if ok:
            recovered += 1
            print(f"✅ Retry succeeded for queued {ch}/{plat} upload: {os.path.basename(vpath)}")
        else:
            kept.append(item)

    _save_queue(kept)
    return recovered
