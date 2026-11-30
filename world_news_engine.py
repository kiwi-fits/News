import os
import re
import json
import time
import asyncio
import subprocess
import feedparser
import requests
import edge_tts
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urlunparse
from config import (
    OUTPUT_DIR, GEMINI_API_KEY, WORLD_NEWS_FEEDS,
    WORLD_VOICE_NAME, WORLD_VOICE_RATE, WORLD_VOICE_PITCH, WORLD_SENTENCE_GAP_MS,
    WORLD_SEEN_ARTICLES_FILE, WORLD_SEEN_TOPICS_FILE, WORLD_REJECTED_ARTICLES_FILE,
    REJECTED_TTL_SECONDS
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9"
}

_session = requests.Session()
_session.headers.update(HEADERS)

ENGLISH_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "will", "would", "could", "should", "about", "after",
    "before", "into", "over", "under", "amid", "says", "said", "say", "new",
    "news", "world", "report", "reports", "breaking", "latest", "update", "live",
    "what", "when", "where", "which", "while", "who", "whom", "whose", "why",
    "how", "more", "most", "some", "many", "such", "than", "then", "there",
    "their", "they", "them", "these", "those", "been", "being", "between",
    "during", "against", "within", "without", "through", "across", "near",
    "just", "only", "also", "very", "even", "still", "back", "down", "make",
    "made", "take", "took", "year", "years", "month", "months", "week", "weeks",
    "day", "days", "today", "yesterday", "tomorrow", "first", "last", "next",
    "high", "low", "big", "top", "one", "two", "three", "four", "five", "all",
    "any", "but", "not", "out", "off", "can", "may", "might", "must", "its"
}


def normalize_world_url(url):
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
        clean_path = p.path.rstrip("/")
        return urlunparse((p.scheme, p.netloc, clean_path, "", "", "")).lower()
    except Exception:
        return url.strip().lower()


def extract_english_keywords(text):
    """
    Extracts significant English content words (proper nouns, places, topics),
    filtering out common English stopwords to prevent false cross-source matches.
    """
    if not text:
        return set()
    words = re.findall(r"[a-zA-Z0-9]{3,}", text.lower())
    return {w for w in words if w not in ENGLISH_STOPWORDS and not w.isdigit()}


def load_world_seen_topics():
    if not os.path.exists(WORLD_SEEN_TOPICS_FILE):
        return []
    try:
        with open(WORLD_SEEN_TOPICS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        now = time.time()
        return [t for t in data if (now - t.get("timestamp", 0)) <= 48 * 3600]
    except Exception:
        return []


def record_world_seen_topic(title, link=""):
    keywords = list(extract_english_keywords(title))
    if not keywords:
        return
    topics = load_world_seen_topics()
    topics.insert(0, {
        "title": title.strip(),
        "link": link.strip() if link else "",
        "keywords": keywords,
        "timestamp": int(time.time())
    })
    topics = topics[:500]
    try:
        with open(WORLD_SEEN_TOPICS_FILE, "w", encoding="utf-8") as f:
            json.dump(topics, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Notice: Failed to record world seen topic: {e}")


def is_world_duplicate_topic(candidate_title, candidate_summary=""):
    c_words = extract_english_keywords(candidate_title)
    if len(c_words) < 2 and candidate_summary:
        c_words |= extract_english_keywords(candidate_summary[:180])
    if not c_words:
        return False, ""

    for topic in load_world_seen_topics():
        p_words = set(topic.get("keywords") or [])
        if not p_words:
            continue
        overlap = c_words & p_words
        union = c_words | p_words
        jaccard = len(overlap) / len(union) if union else 0.0
        if len(overlap) >= 3 or (len(overlap) >= 2 and jaccard >= 0.28):
            return True, topic.get("title", "")
    return False, ""


def load_world_seen_articles():
    if os.path.exists(WORLD_SEEN_ARTICLES_FILE):
        try:
            with open(WORLD_SEEN_ARTICLES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data) if isinstance(data, list) else set()
        except Exception:
            return set()
    return set()


def mark_world_article_seen(url, title=None):
    if not url and not title:
        return
    seen = load_world_seen_articles()
    if url:
        seen.add(url.strip())
        norm_u = normalize_world_url(url)
        if norm_u:
            seen.add(norm_u)
    if title:
        clean_t = re.sub(r"[\W_]+", "", title.strip().lower())
        if clean_t:
            seen.add(f"title:{clean_t}")
        record_world_seen_topic(title, url or "")

    seen_list = list(seen)[-10000:]
    try:
        with open(WORLD_SEEN_ARTICLES_FILE, "w", encoding="utf-8") as f:
            json.dump(seen_list, f, ensure_ascii=False)
    except Exception as e:
        print(f"Notice: Failed to save world seen article: {e}")


def is_world_article_seen(article, seen_set=None):
    if seen_set is None:
        seen_set = load_world_seen_articles()
    link = (article.get("link") or "").strip()
    title = (article.get("title") or "").strip()

    if link and (link in seen_set or normalize_world_url(link) in seen_set):
        return True
    if title:
        clean_t = re.sub(r"[\W_]+", "", title.lower())
        if clean_t and f"title:{clean_t}" in seen_set:
            return True
        is_dup, matched = is_world_duplicate_topic(title, article.get("summary", ""))
        if is_dup:
            print(f"🛡️ [World Dedup] Blocking duplicate story '{title[:55]}...' (Matches: '{matched[:55]}...')")
            mark_world_article_seen(link, title)
            return True
    return False


def load_world_rejected():
    if not os.path.exists(WORLD_REJECTED_ARTICLES_FILE):
        return []
    try:
        with open(WORLD_REJECTED_ARTICLES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        now = time.time()
        return [x for x in data if (now - x.get("timestamp", 0)) <= REJECTED_TTL_SECONDS]
    except Exception:
        return []


def record_world_rejected(article, reason="NO_AUTHENTIC_MEDIA"):
    rejected = load_world_rejected()
    link = (article.get("link") or "").strip()
    title = (article.get("title") or "").strip()
    for item in rejected:
        if (link and item.get("link") == link) or (title and item.get("title") == title):
            return
    rejected.insert(0, {
        "title": title,
        "link": link,
        "source": article.get("source", ""),
        "reason": reason,
        "timestamp": int(time.time())
    })
    now = time.time()
    fresh = [x for x in rejected if (now - x.get("timestamp", 0)) <= REJECTED_TTL_SECONDS]
    try:
        with open(WORLD_REJECTED_ARTICLES_FILE, "w", encoding="utf-8") as f:
            json.dump(fresh, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def is_world_rejected(article):
    link = (article.get("link") or "").strip()
    title = (article.get("title") or "").strip()
    for r in load_world_rejected():
        if (link and r.get("link") == link) or (title and r.get("title") == title):
            return True
    return False


def _clean_html(raw_html):
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    return re.sub(r"\s+", " ", soup.get_text()).strip()


def _extract_rss_image(entry):
    if "media_content" in entry and entry.media_content:
        for m in entry.media_content:
            if m.get("url"):
                return m["url"]
    if "media_thumbnail" in entry and entry.media_thumbnail:
        for t in entry.media_thumbnail:
            if t.get("url"):
                return t["url"]
    if "enclosures" in entry and entry.enclosures:
        for enc in entry.enclosures:
            if enc.get("type", "").startswith("image/") and enc.get("href"):
                return enc["href"]
    return None


def fetch_latest_world_news(limit_per_feed=8):
    """
    Fetches fresh English world news from BBC, Al Jazeera, The Guardian,
    Sky News, France 24, NPR, CNBC, AP News, Reuters, and Tech/Science feeds.
    """
    all_stories = []
    seen_titles = set()
    seen_links = set()

    for feed_cfg in WORLD_NEWS_FEEDS:
        source_name = feed_cfg["name"]
        url = feed_cfg["url"]
        category = feed_cfg["category"]

        try:
            resp = _session.get(url, timeout=10)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.content)
            count = 0
            for entry in feed.entries:
                if count >= limit_per_feed:
                    break
                title = _clean_html(entry.get("title", ""))
                # Clean trailing publisher tag from Google News titles (e.g. "Headline - Reuters")
                if " - " in title and "news.google.com" in url:
                    title = title.rsplit(" - ", 1)[0].strip()

                link = (entry.get("link") or "").strip()
                if not title or len(title) < 15 or not link:
                    continue

                norm_t = re.sub(r"[\W_]+", "", title.lower())
                if norm_t in seen_titles or link in seen_links:
                    continue

                summary = _clean_html(entry.get("summary", entry.get("description", "")))
                img_url = _extract_rss_image(entry)

                seen_titles.add(norm_t)
                seen_links.add(link)
                all_stories.append({
                    "title": title,
                    "summary": summary,
                    "full_text": "",
                    "link": link,
                    "source": source_name,
                    "category": category,
                    "image_url": img_url,
                    "published": entry.get("published", "")
                })
                count += 1
        except Exception as e:
            print(f"Notice: World feed error ({source_name}): {e}")

    # Interleave feeds slightly by keeping top stories from diverse portals first
    return all_stories


def fetch_world_article_full_text(url):
    if not url:
        return ""
    try:
        resp = _session.get(url, allow_redirects=True, timeout=10)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            container = soup.find("article") or soup.find("main") or soup
            paras = [re.sub(r"\s+", " ", p.get_text()).strip() for p in container.find_all("p")]
            valid = [p for p in paras if len(p) > 45 and "cookie" not in p.lower() and "subscribe" not in p.lower()]
            return " ".join(valid[:12])[:3000]
    except Exception:
        pass
    return ""


def rewrite_world_news_with_gemini(headline, full_text, category="world", source_name="International Desk"):
    """
    Rewrites an English world news article into an original, BBC/Reuters-style
    35-55 second international broadcast script using Google Gemini.
    """
    if not GEMINI_API_KEY:
        return _fallback_world_script(headline, full_text, category)

    prompt = f"""You are a senior international news broadcast anchor writing a 35-to-50-second English vertical video news brief (for Facebook Reels & YouTube Shorts).

ARTICLE HEADLINE: {headline}
CATEGORY: {category}
ARTICLE CONTEXT: {full_text[:2500] if full_text else headline}

INSTRUCTIONS:
1. Write a completely original, factual, objective international broadcast script in crisp English (65 to 95 words, 4-5 punchy sentences).
2. NEVER mention rival news outlets or portal names (like BBC, CNN, Reuters, AP, Guardian, Al Jazeera) in the script or caption.
3. Start directly with the most impactful fact, then explain the key context and global significance.
4. Create a crisp, high-impact broadcast "headline" (max 68 characters) suitable for a lower-third news chyron.
5. Add one thoughtful "engagement_question" for viewers in the comments.
6. Create a concise, engaging "caption" with 5-7 relevant international hashtags (#WorldNews #GlobalNews #BreakingNews etc.).

Respond ONLY with valid JSON:
{{
  "headline": "...",
  "voiceover_script": "...",
  "engagement_question": "...",
  "caption": "..."
}}"""

    models_to_try = ["gemini-flash-lite-latest", "gemini-flash-latest"]
    for model_name in models_to_try:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}
            }
            resp = _session.post(url, json=payload, timeout=25)
            if resp.status_code == 429:
                print(f"Gemini {model_name} rate-limited (429), trying next...")
                continue
            if resp.status_code == 200:
                data = resp.json()
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.S).strip()
                parsed = json.loads(raw_text)
                if parsed.get("voiceover_script") and parsed.get("headline"):
                    return parsed
        except Exception as e:
            print(f"Gemini World News {model_name} notice: {e}")

    return _fallback_world_script(headline, full_text, category)


def _fallback_world_script(headline, full_text, category="world"):
    clean_h = (headline or "Global Update").strip()
    body = (full_text or "").strip()
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if len(s.strip()) > 25][:3]
    script = f"{clean_h}. " + " ".join(sents)
    if len(script.split()) < 25:
        script = f"Major international developments are unfolding today. {clean_h}. Officials and observers worldwide are closely monitoring the situation as further details emerge."
    return {
        "headline": clean_h[:68],
        "voiceover_script": script[:650],
        "engagement_question": "What are your thoughts on this global development? Share your view below.",
        "caption": f"🌍 {clean_h}\n\nWhat do you think about this development? Let us know in the comments 👇\n\n#WorldNews #GlobalNews #BreakingNews #InternationalNews #CurrentEvents #Reels"
    }


def _get_audio_duration(file_path):
    if not file_path or not os.path.exists(file_path):
        return 0.0
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", file_path],
            capture_output=True, text=True, check=True
        )
        return float(res.stdout.strip())
    except Exception:
        return 0.0


async def _synth_english_part(text, part_file, voice, rate, pitch):
    c = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
        boundary="WordBoundary"
    )
    words = []
    audio_bytes = bytearray()
    async for chunk in c.stream():
        if chunk["type"] == "audio":
            audio_bytes.extend(chunk["data"])
        elif chunk["type"] == "WordBoundary":
            words.append({
                "text": chunk["text"],
                "start": round(chunk["offset"] / 10_000_000.0, 3),
                "end": round((chunk["offset"] + chunk["duration"]) / 10_000_000.0, 3)
            })
    with open(part_file, "wb") as f:
        f.write(audio_bytes)
    return words


def generate_world_voice_with_subtitles(text, filename_prefix="world_voice"):
    """
    Synthesizes crisp English international broadcast narration with Edge-TTS
    and returns (audio_path, duration, word_subtitles).
    """
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_mp3 = os.path.join(OUTPUT_DIR, f"{filename_prefix}_{int(time.time())}.mp3")
    clean_text = re.sub(r"\s+", " ", (text or "").strip())
    if not clean_text:
        return None, 0.0, []

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean_text) if s.strip()]
    if not sentences:
        sentences = [clean_text]

    async def _run():
        import tempfile, shutil
        tmp_dir = tempfile.mkdtemp(prefix="world_tts_")
        part_files = []
        all_words = []
        current_offset = 0.0
        gap_sec = WORLD_SENTENCE_GAP_MS / 1000.0
        silence_file = os.path.join(tmp_dir, "silence.mp3")

        try:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                 "-t", f"{gap_sec:.3f}", "-q:a", "9", "-acodec", "libmp3lame", silence_file],
                capture_output=True, check=True
            )
            has_silence = os.path.exists(silence_file)
        except Exception:
            has_silence = False

        for idx, sent in enumerate(sentences):
            p_file = os.path.join(tmp_dir, f"part_{idx}.mp3")
            words = await _synth_english_part(sent, p_file, WORLD_VOICE_NAME, WORLD_VOICE_RATE, WORLD_VOICE_PITCH)
            dur = _get_audio_duration(p_file)
            for w in words:
                all_words.append({
                    "text": w["text"],
                    "start": round(current_offset + w["start"], 3),
                    "end": round(current_offset + w["end"], 3)
                })
            part_files.append(p_file)
            current_offset += dur
            if idx < len(sentences) - 1 and has_silence:
                part_files.append(silence_file)
                current_offset += gap_sec

        concat_list = os.path.join(tmp_dir, "concat.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for pf in part_files:
                f.write(f"file '{pf}'\n")

        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_list,
             "-c:a", "libmp3lame", "-b:a", "192k", out_mp3],
            capture_output=True, check=True
        )
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return _get_audio_duration(out_mp3), all_words

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        duration, words = loop.run_until_complete(_run())
        loop.close()
        print(f"🎙️ World News Voiceover: {os.path.basename(out_mp3)} ({duration:.1f}s, {len(words)} words) using {WORLD_VOICE_NAME}")
        return out_mp3, duration, words
    except Exception as e:
        print(f"❌ World News TTS error: {e}")
        return None, 0.0, []
