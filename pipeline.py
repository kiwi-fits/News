import os
import re
import time
import json
from urllib.parse import urlparse, urlunparse
from news_fetcher import fetch_latest_news
from config import OUTPUT_DIR, SEEN_ARTICLES_FILE, REJECTED_ARTICLES_FILE, REJECTED_TTL_SECONDS

HISTORY_FILE = os.path.join(os.path.dirname(__file__), "reels_history.json")
NEWS_SEEN_TOPICS_FILE = os.path.join(os.path.dirname(__file__), "news_seen_topics.json")

TAMIL_STOPWORDS = {
    'மற்றும்', 'குறித்து', 'விசேட', 'அறிவிப்பு', 'செய்தி', 'செய்திகள்', 'இலங்கை', 'இலங்கையில்',
    'என', 'என்று', 'உள்ள', 'ஒரு', 'பற்றி', 'முதல்', 'வரை', 'ஆனால்', 'அல்லது',
    'அதில்', 'இதனை', 'அவர்', 'இவர்', 'இன்று', 'நேற்று', 'நாளை', 'செய்ய', 'செய்த',
    'பல்வேறு', 'பல', 'முக்கிய', 'தொடர்பில்', 'தொடர்பான', 'ஆகிய', 'என்பது', 'வந்த',
    'உள்ளது', 'உள்ளனர்', 'பட்டது', 'பெற்ற', 'கொழும்பு', 'நாடு'
}

def normalize_news_url(url):
    """
    Normalizes news URLs by removing tracking/analytics query params (?utm_..., ?at_medium=...)
    and standardizing subdomains (tamil.adaderana.lk -> adaderanatamil.lk) to prevent duplicate fetches.
    """
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
        clean_path = p.path.rstrip('/')
        clean_url = urlunparse((p.scheme, p.netloc, clean_path, '', '', '')).lower()
        clean_url = clean_url.replace("tamil.adaderana.lk", "adaderanatamil.lk")
        return clean_url
    except Exception:
        return url.strip().lower()

def extract_tamil_keywords(text):
    """
    Extracts significant content words from Tamil text, stripping common grammatical suffixes.
    Enables fuzzy semantic deduplication across different news portals reporting the same event.
    """
    if not text:
        return set()
    words = re.findall(r'[\u0b80-\u0bffa-zA-Z0-9]{3,}', text.lower())
    clean_words = []
    for w in words:
        if w in TAMIL_STOPWORDS:
            continue
        # Strip common Tamil inflectional suffixes (case markers, plural, adverbial)
        stem = re.sub(r'(இல்|க்கு|ஆல்|உடன்|ஆக|கள்|ஐ|ற்கு|வது|மாக|பில்|ரின்)$', '', w)
        clean_words.append(stem if len(stem) >= 3 else w)
    return set(clean_words)

def load_seen_topics():
    """Loads recorded topic signatures (last 48 hours / up to 500 stories)."""
    if os.path.exists(NEWS_SEEN_TOPICS_FILE):
        try:
            with open(NEWS_SEEN_TOPICS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    now = time.time()
                    # Retain last 48 hours (172,800 seconds)
                    fresh = [t for t in data if (now - t.get("timestamp", 0)) <= 172800]
                    return fresh
        except Exception:
            pass
    return []

def record_seen_topic(title, link=""):
    """Records a published story's significant keywords into the topic deduplication database."""
    if not title:
        return
    kws = list(extract_tamil_keywords(title))
    if not kws:
        return

    topics = load_seen_topics()
    entry = {
        "title": title[:120],
        "keywords": kws,
        "link": normalize_news_url(link),
        "timestamp": int(time.time())
    }
    topics.insert(0, entry)
    topics = topics[:500]

    try:
        with open(NEWS_SEEN_TOPICS_FILE, "w", encoding="utf-8") as f:
            json.dump(topics, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"Notice: Failed to record seen topic: {e}")

def is_article_duplicate_topic(candidate_title, candidate_summary=""):
    """
    Checks if an incoming article covers the exact same breaking news story
    that was already published by another news outlet in the last 48 hours.
    Returns: (is_duplicate: bool, matched_past_title: str)
    """
    if not candidate_title:
        return False, ""

    c_words = extract_tamil_keywords(candidate_title)
    if candidate_summary:
        c_words.update(extract_tamil_keywords(candidate_summary))

    if len(c_words) < 2:
        return False, ""

    # 1. Check against recorded topics in news_seen_topics.json
    past_topics = load_seen_topics()
    for topic in past_topics:
        p_words = set(topic.get("keywords") or [])
        if not p_words:
            continue
        overlap = c_words & p_words
        union = c_words | p_words
        jaccard = len(overlap) / len(union) if union else 0.0

        # Duplicate rule: 3+ content keywords match OR (2+ keywords with >= 28% Jaccard)
        if len(overlap) >= 3 or (len(overlap) >= 2 and jaccard >= 0.28):
            return True, topic.get("title", "")

    # 2. Check against recent 10 reels in history
    recent_reels = load_history()
    for reel in recent_reels:
        r_title = reel.get("headline") or reel.get("title") or ""
        r_words = extract_tamil_keywords(r_title)
        if not r_words:
            continue
        overlap = c_words & r_words
        union = c_words | r_words
        jaccard = len(overlap) / len(union) if union else 0.0

        if len(overlap) >= 3 or (len(overlap) >= 2 and jaccard >= 0.28):
            return True, r_title

    return False, ""

def load_rejected_articles():
    """
    Loads rejected articles from rejected_articles.json,
    automatically pruning any entries older than 2 hours (REJECTED_TTL_SECONDS).
    """
    if not os.path.exists(REJECTED_ARTICLES_FILE):
        return []
    try:
        with open(REJECTED_ARTICLES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []

        now = time.time()
        fresh = [item for item in data if (now - item.get("timestamp", 0)) <= REJECTED_TTL_SECONDS]
        if len(fresh) != len(data):
            try:
                with open(REJECTED_ARTICLES_FILE, "w", encoding="utf-8") as f:
                    json.dump(fresh, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        return fresh
    except Exception:
        return []

def is_article_rejected(article, rejected_list=None):
    if rejected_list is None:
        rejected_list = load_rejected_articles()
    link = (article.get("link") or "").strip()
    title = (article.get("title") or "").strip()
    for r in rejected_list:
        if link and r.get("link") == link:
            return True
        if title and r.get("title") == title:
            return True
    return False

def _load_seen_articles_list():
    if os.path.exists(SEEN_ARTICLES_FILE):
        try:
            with open(SEEN_ARTICLES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []
    return []

def load_seen_articles():
    return set(_load_seen_articles_list())

def mark_article_seen(url, title=None, summary=""):
    if not url and not title:
        return
    seen_list = _load_seen_articles_list()
    seen = set(seen_list)
    new_keys = []
    if url:
        u = url.strip()
        if u and u not in seen:
            new_keys.append(u)
            seen.add(u)
        norm_u = normalize_news_url(url)
        if norm_u and norm_u not in seen:
            new_keys.append(norm_u)
            seen.add(norm_u)
    if title:
        clean_t = re.sub(r'[\W_]+', '', title.strip().lower())
        tkey = f"title:{clean_t}" if clean_t else ""
        if tkey and tkey not in seen:
            new_keys.append(tkey)
            seen.add(tkey)
        # Record into semantic topic registry to block cross-portal duplicates
        record_seen_topic(title, url)

    # Retain up to 3,000 most-recent seen signatures in chronological order
    seen_list.extend(new_keys)
    if len(seen_list) > 3000:
        seen_list = seen_list[-3000:]
    try:
        with open(SEEN_ARTICLES_FILE, "w", encoding="utf-8") as f:
            json.dump(seen_list, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"Notice: Failed to save seen article: {e}")

def is_article_seen(article, seen_set=None):
    if seen_set is None:
        seen_set = load_seen_articles()

    # 1. Direct URL check (original & normalized)
    link = (article.get("link") or "").strip()
    if link:
        if link in seen_set or normalize_news_url(link) in seen_set:
            return True

    # 2. Exact Title check (cleaned)
    title = (article.get("title") or "").strip()
    if title:
        clean_t = re.sub(r'[\W_]+', '', title.lower())
        if clean_t and f"title:{clean_t}" in seen_set:
            return True

    # 3. Fuzzy Semantic Topic check (detects duplicate reporting across different news sources)
    if title:
        summary = (article.get("summary") or "").strip()
        is_dup, matched_title = is_article_duplicate_topic(title, summary)
        if is_dup:
            print(f"⏩ DUPLICATE NEWS SKIPPED: '{title[:45]}...' matches already published story '{matched_title[:45]}...'")
            mark_article_seen(link, title)
            return True

    return False

def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data[:50] if isinstance(data, list) else []
        except Exception:
            return []
    return []

def save_history(item):
    """
    Saves the reel to history, keeping up to the last 50 posts in the database.
    """
    history = load_history()
    # Check if item with same id already in history
    for i, h in enumerate(history):
        if h.get("id") == item.get("id"):
            history[i] = item
            try:
                with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                    json.dump(history[:50], f, ensure_ascii=False, separators=(",", ":"))
            except Exception:
                pass
            return

    history.insert(0, item)
    history = history[:50]
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"Error saving history: {e}")

def prune_stale_media(max_age_seconds=7200):
    """
    Cleans up orphaned or stale generated media files in OUTPUT_DIR older than max_age_seconds
    (default 2 hours) if not referenced in recent history (last 10 items).
    Keeps repository lightweight, fast, and prevents disk accumulation.
    """
    if not os.path.exists(OUTPUT_DIR):
        return

    active_files = set()
    # 1. Main Reels history
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                hist = json.load(f)
                if isinstance(hist, list):
                    for h in hist[:10]:
                        for k in ("video_file", "voice_file", "visual_file", "media_file"):
                            v = h.get(k)
                            if isinstance(v, list):
                                for sub in v:
                                    if sub: active_files.add(os.path.basename(sub))
                            elif isinstance(v, str) and v:
                                active_files.add(os.path.basename(v))
    except Exception:
        pass

    # 2. Christian Devotional history
    try:
        from config import CHRISTIAN_HISTORY_FILE
        if os.path.exists(CHRISTIAN_HISTORY_FILE):
            with open(CHRISTIAN_HISTORY_FILE, "r", encoding="utf-8") as f:
                ch_hist = json.load(f)
                if isinstance(ch_hist, list):
                    for h in ch_hist[:30]:
                        for k in ("video_file", "voice_file", "visual_files"):
                            v = h.get(k)
                            if isinstance(v, list):
                                for sub in v:
                                    if sub: active_files.add(os.path.basename(sub))
                            elif isinstance(v, str) and v:
                                active_files.add(os.path.basename(v))
    except Exception:
        pass

    # 3. Protect videos queued for retry
    try:
        from upload_retry import get_protected_video_files
        active_files.update(get_protected_video_files())
    except Exception:
        pass

    now = time.time()
    cleaned = 0
    try:
        for fname in os.listdir(OUTPUT_DIR):
            if fname.startswith(".") or fname == ".gitkeep":
                continue
            fpath = os.path.join(OUTPUT_DIR, fname)
            if not os.path.isfile(fpath):
                continue
            if fname in active_files:
                continue
            # Aggressively remove temporary overlays, downloaded Pixabay clips, and intermediate frames
            is_temp = fname.startswith("temp_") or fname.startswith("christian_overlay_") or fname.startswith("pixabay_") or fname.endswith(".tmp")
            threshold = 120 if is_temp else max_age_seconds
            try:
                if (now - os.path.getmtime(fpath)) > threshold:
                    os.remove(fpath)
                    cleaned += 1
            except Exception:
                pass
    except Exception:
        pass

    if cleaned > 0:
        print(f"🧹 Pruned {cleaned} stale/orphaned media file(s) from generated/")

def clear_old_pending_news(limit_per_feed=30):
    """
    Purges all old pending news backlog so the local server starts with a clean slate:
    1. Prunes stale/orphaned media files in generated/ directory.
    2. Resets rejected_articles.json.
    3. Fetches all currently existing feed headlines (Ada Derana, Virakesari, Thinakaran, BBC, Google News)
       and registers their links, normalized URLs, and titles into seen_articles.json.
    4. Records them into seen_topics so duplicate checks recognize them.
    Result: Only brand-new breaking news that arrives *after* this moment will be fetched and processed.
    """
    print("🧹 [News Fresh Start] Purging old pending news backlog from feeds...")
    prune_stale_media(max_age_seconds=0)

    # 1. Reset rejected articles
    if os.path.exists(REJECTED_ARTICLES_FILE):
        try:
            with open(REJECTED_ARTICLES_FILE, "w", encoding="utf-8") as f:
                json.dump([], f)
        except Exception as e:
            print(f"Notice: Failed to clear rejected articles: {e}")

    # 2. Baseline all current feed articles as seen
    seen = load_seen_articles()
    cleared_count = 0
    try:
        articles = fetch_latest_news(limit_per_feed=limit_per_feed, fetch_full_body=False)
        for art in articles:
            link = (art.get("link") or "").strip()
            title = (art.get("title") or "").strip()
            if link:
                seen.add(link)
                norm_u = normalize_news_url(link)
                if norm_u:
                    seen.add(norm_u)
            if title:
                clean_t = re.sub(r'[\W_]+', '', title.lower())
                if clean_t:
                    seen.add(f"title:{clean_t}")
                record_seen_topic(title, link)
            cleared_count += 1

        seen_list = list(seen)
        if len(seen_list) > 10000:
            seen_list = seen_list[-10000:]
        with open(SEEN_ARTICLES_FILE, "w", encoding="utf-8") as f:
            json.dump(seen_list, f, ensure_ascii=False)
        print(f"✅ [News Fresh Start] Baseline set: {cleared_count} backlogged news stories marked as seen. Queue reset to 0.")
        return {"success": True, "cleared_count": cleared_count}
    except Exception as e:
        print(f"⚠️ [News Fresh Start] Error while baselining news feeds: {e}")
        return {"success": False, "error": str(e), "cleared_count": cleared_count}

_DRY_ADMIN_KEYWORDS = (
    "விண்ணப்பங்கள் கோரப்படுகின்றன",
    "விண்ணப்பங்கள் ஆரம்பம்",
    "விண்ணப்பிக்கலாம்",
    "கால அவகாசம் நீடிப்பு",
    "பரீட்சை அட்டவணை",
    "பரீட்சை பெறுபேறு",
    "அறிவித்தல் வெளியீடு",
    "வர்த்தமானி அறிவித்தல்",
)


def is_dry_admin_notice(title: str) -> bool:
    """Filters out dry procedural/administrative notices that get zero social engagement."""
    t = (title or "").strip()
    return any(k in t for k in _DRY_ADMIN_KEYWORDS)
