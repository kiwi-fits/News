"""Lightweight trending-topic fetcher for timely, original Christian devotional reels."""

from datetime import datetime, timedelta, timezone
import random
import re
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
        q = "Jesus OR Bible verse OR Christian prayer"
        if datetime.now().month == 12:
            q = "Christmas Jesus OR Bible promise OR Christian prayer"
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
            title = (item.get("snippet", {}).get("title") or "").strip()
            clean = re.sub(r"#\S+", "", title).strip()
            if clean and not any(b in clean.lower() for b in _BLOCKED_TERMS):
                titles.append(clean[:100])
        return titles
    except Exception:
        return []


def _fetch_google_trends_topics(max_results: int = 10) -> list[str]:
    """Fetch safe daily search trends from Google Trends RSS."""
    topics = []
    for url in TRENDS_RSS_URLS:
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=8)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:max_results]:
                title = (entry.get("title") or "").strip()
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
