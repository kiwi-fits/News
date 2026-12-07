"""Fallback video fetcher using Wikimedia Commons' open MediaWiki API (no API key required)."""

import os
import random
import requests

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "TamilAINewsReelsBot/1.0 (https://github.com/kiwi-fits/News)"}

DEFAULT_QUERIES = [
    "Jesus Christ",
    "Crucifixion cross",
    "Cathedral church interior",
    "Christian cross",
]


def fetch_wikimedia_jesus_video(output_dir: str, query: str | None = None, min_duration: int = 5) -> str | None:
    """Search Wikimedia Commons for a public-domain/CC >=720p video of Jesus, Cross, or Church."""
    q = query or random.choice(DEFAULT_QUERIES)
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",  # File: namespace
        "gsrsearch": f"{q} filetype:video",
        "gsrlimit": "15",
        "prop": "videoinfo",
        "viprop": "url|size|mime",
    }
    try:
        resp = requests.get(COMMONS_API, params=params, headers=HEADERS, timeout=12)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception as e:
        print(f"⚠️ Wikimedia Commons search failed: {e}")
        return None

    candidates = []
    for page in pages.values():
        vinfo_list = page.get("videoinfo") or []
        if not vinfo_list:
            continue
        vi = vinfo_list[0]
        url = vi.get("url")
        width = vi.get("width", 0)
        duration = vi.get("duration", 0) or 0
        mime = (vi.get("mime") or "").lower()
        if not url or width < 720 or duration < min_duration:
            continue
        if not any(ext in mime for ext in ("webm", "mp4", "ogg")):
            continue
        candidates.append((page.get("pageid", 0), url, mime))

    if not candidates:
        return None

    page_id, url, mime = random.choice(candidates)
    ext = "mp4" if "mp4" in mime else ("ogv" if "ogg" in mime else "webm")
    os.makedirs(output_dir, exist_ok=True)
    out_path = os.path.join(output_dir, f"wikimedia_jesus_{page_id}.{ext}")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 50_000:
        return out_path

    try:
        with requests.get(url, headers=HEADERS, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
        if os.path.getsize(out_path) > 50_000:
            print(f"🎬 Downloaded Wikimedia Commons fallback clip: {out_path}")
            return out_path
    except Exception as e:
        print(f"⚠️ Wikimedia Commons download failed: {e}")
    return None


def fetch_wikimedia_news_image(query: str, output_dir: str) -> str | None:
    """Search Wikimedia Commons for a >=720px public-domain/CC image for News fallback."""
    if not query or not query.strip():
        return None
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{query.strip()} filetype:bitmap",
        "gsrlimit": "10",
        "prop": "imageinfo",
        "iiprop": "url|size|mime",
    }
    try:
        resp = requests.get(COMMONS_API, params=params, headers=HEADERS, timeout=12)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception as e:
        print(f"⚠️ Wikimedia image search failed: {e}")
        return None

    candidates = []
    for page in pages.values():
        iinfo = (page.get("imageinfo") or [None])[0]
        if not iinfo:
            continue
        url = iinfo.get("url")
        width = iinfo.get("width", 0)
        mime = (iinfo.get("mime") or "").lower()
        if not url or width < 720 or not any(t in mime for t in ("jpeg", "jpg", "png", "webp")):
            continue
        candidates.append((page.get("pageid", 0), url, mime))

    if not candidates:
        return None

    page_id, url, mime = random.choice(candidates)
    ext = "png" if "png" in mime else ("webp" if "webp" in mime else "jpg")
    os.makedirs(output_dir, exist_ok=True)
    out_path = os.path.join(output_dir, f"wikimedia_news_{page_id}.{ext}")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 10_000:
        return out_path

    try:
        with requests.get(url, headers=HEADERS, stream=True, timeout=20) as r:
            r.raise_for_status()
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
        if os.path.getsize(out_path) > 10_000:
            return out_path
    except Exception as e:
        print(f"⚠️ Wikimedia image download failed: {e}")
    return None
