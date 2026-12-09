"""Lightweight trending-topic & trending-hashtag fetcher for timely, original reels."""

from datetime import datetime, timedelta, timezone
import html
import random
import re
import time
import feedparser
import requests

TRENDS_RSS_URLS = [
    "https://trends.google.com/trending/rss?geo=US",
    "https://trends.google.com/trending/rss?geo=PH",
    "https://trends.google.com/trending/rss?geo=IN",
]

_HEADERS = {"User-Agent": "TamilAINewsReelsBot/1.0"}

# Avoid sensitive/inappropriate topics for devotional content
_BLOCKED_TERMS = {
    "porn", "sex", "xxx", "betting", "casino", "gambling", "murder", "kill",
    "suicide", "arrest", "scandal", "nsfw", "nude", "crypto scam",
}

_SPAM_TAGS = {
    "fyp", "foryou", "foryoupage", "viral", "trending", "explore", "explorepage",
    "reels", "reel", "shorts", "short", "tiktok", "dj", "remix", "djremix",
    "subscribe", "follow", "like", "share", "status", "whatsappstatus",
}

_HASHTAG_CACHE: dict[str, tuple[float, list[str]]] = {}
_CACHE_TTL_SEC = 1800  # 30 minutes


def _fetch_youtube_trending_christian_topics(max_results: int = 8) -> list[str]:
    """Fetch popular recent Christian/devotional titles via YouTube Data API when configured."""
    try:
        from youtube_publisher import is_youtube_configured, get_youtube_access_token
        if not is_youtube_configured("christian"):
            return []
        token = get_youtube_access_token("christian")
        if not token:
            return []
        published_after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        q = "Christmas Jesus OR Bible promise OR Christian prayer" if datetime.now().month == 12 else "Jesus OR Bible verse OR Christian prayer"
        resp = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={
                "part": "snippet",
                "q": q,
                "type": "video",
                "order": "viewCount",
                "publishedAfter": published_after,
                "maxResults": max_results,
                "relevanceLanguage": "en",
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if resp.status_code != 200:
            return []
        titles = []
        for item in resp.json().get("items", []):
            title = html.unescape((item.get("snippet", {}).get("title") or "").strip())
            clean = re.sub(r"#\S+", "", title).strip()
            if clean and not any(b in clean.lower() for b in _BLOCKED_TERMS):
                titles.append(clean[:100])
        return titles
    except Exception:
        return []


def _fetch_google_trends_topics(geo_urls: list[str] | None = None, max_results: int = 10) -> list[str]:
    """Fetch safe daily search trends from Google Trends RSS."""
    topics = []
    for url in (geo_urls or TRENDS_RSS_URLS):
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=8)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:max_results]:
                title = html.unescape((entry.get("title") or "").strip())
                if title and not any(b in title.lower() for b in _BLOCKED_TERMS):
                    topics.append(title[:80])
            if topics:
                break
        except Exception:
            continue
    return topics


def get_trending_christian_angle() -> str | None:
    """
    Returns a timely trending topic/theme string to inspire an original Bible reel,
    preferring popular YouTube Christian topics first and Google Trends second.
    """
    yt_topics = _fetch_youtube_trending_christian_topics()
    if yt_topics:
        return random.choice(yt_topics)

    gt_topics = _fetch_google_trends_topics()
    if gt_topics:
        return random.choice(gt_topics)

    return None


def _normalize_hashtag(raw: str) -> str | None:
    """Convert raw tag or phrase into a clean alphanumeric CamelCase #Hashtag."""
    cleaned = re.sub(r"[^A-Za-z0-9\s]", "", html.unescape(raw).lstrip("#")).strip()
    if not cleaned:
        return None
    parts = cleaned.split()
    tag = "".join(p[0].upper() + p[1:] if len(p) > 1 else p.upper() for p in parts)
    if not (3 <= len(tag) <= 28):
        return None
    low = tag.lower()
    if low in _SPAM_TAGS or any(b in low for b in _BLOCKED_TERMS):
        return None
    return f"#{tag}"


def _fetch_youtube_trending_hashtags(channel: str = "christian") -> list[str]:
    """Extract popular hashtags & tags from top-viewed recent YouTube videos in this niche."""
    try:
        from youtube_publisher import is_youtube_configured, get_youtube_access_token
        if not is_youtube_configured(channel):
            return []
        token = get_youtube_access_token(channel)
        if not token:
            return []

        published_after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if channel == "news":
            q = "Tamil breaking news OR Sri Lanka Tamil news"
            lang = "ta"
        elif datetime.now().month == 12:
            q = "Christmas Jesus prayer OR Bible verse"
            lang = "en"
        else:
            q = "Jesus Bible verse OR Christian prayer"
            lang = "en"

        s_resp = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={
                "part": "id",
                "q": q,
                "type": "video",
                "order": "viewCount",
                "publishedAfter": published_after,
                "maxResults": 8,
                "relevanceLanguage": lang,
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if s_resp.status_code != 200:
            return []
        video_ids = [it["id"]["videoId"] for it in s_resp.json().get("items", []) if it.get("id", {}).get("videoId")]
        if not video_ids:
            return []

        v_resp = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet", "id": ",".join(video_ids)},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if v_resp.status_code != 200:
            return []

        counts: dict[str, int] = {}
        for item in v_resp.json().get("items", []):
            snip = item.get("snippet", {})
            raw_tags = list(snip.get("tags") or [])
            desc_text = f"{snip.get('title', '')} {snip.get('description', '')}"
            raw_tags.extend(re.findall(r"#([A-Za-z0-9_]{3,28})", desc_text))
            for rt in raw_tags:
                norm = _normalize_hashtag(rt)
                if norm:
                    counts[norm] = counts.get(norm, 0) + 1

        return [tag for tag, _ in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)]
    except Exception:
        return []


def get_trending_hashtags(channel: str = "christian", limit: int = 4) -> list[str]:
    """Return cached live trending #hashtags for the given channel ('christian' or 'news')."""
    now = time.time()
    cached = _HASHTAG_CACHE.get(channel)
    if cached and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1][:limit]

    tags = _fetch_youtube_trending_hashtags(channel=channel)
    if len(tags) < limit:
        geo = ["https://trends.google.com/trending/rss?geo=IN"] if channel == "news" else TRENDS_RSS_URLS
        for topic in _fetch_google_trends_topics(geo_urls=geo, max_results=6):
            norm = _normalize_hashtag(topic)
            if norm and norm not in tags:
                tags.append(norm)

    if channel == "christian" and datetime.now().month == 12:
        for seasonal in ("#Christmas", "#JesusIsBorn", "#Advent"):
            if seasonal not in tags:
                tags.insert(0, seasonal)

    _HASHTAG_CACHE[channel] = (now, tags)
    return tags[:limit]


def merge_hashtags(base_hashtags: str, channel: str = "christian", max_extra: int = 3, max_total: int = 9) -> str:
    """Append up to max_extra live trending hashtags to base_hashtags without duplicates or bloat."""
    base_list = [t for t in (base_hashtags or "").split() if t.startswith("#")]
    seen_low = {t.lower() for t in base_list}
    added = 0
    for tag in get_trending_hashtags(channel=channel, limit=max_extra + 3):
        if len(base_list) >= max_total or added >= max_extra:
            break
        if tag.lower() not in seen_low:
            base_list.append(tag)
            seen_low.add(tag.lower())
            added += 1
    return " ".join(base_list)


def get_trending_hook_examples(channel: str = "christian", limit: int = 3) -> list[str]:
    """Return top-performing recent hook/title examples in this niche (cleaned of hashtags)."""
    if channel == "christian":
        titles = _fetch_youtube_trending_christian_topics(max_results=max(limit * 2, 6))
        return [t for t in titles if len(t) >= 12][:limit]
    return []
