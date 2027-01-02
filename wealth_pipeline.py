"""
WealthPulse AI — Automated 9:16 Personal Finance & AI Tools Reels Pipeline.

1. Fetches fresh AI Tools & Personal Finance stories from free RSS feeds (or rotates evergreen frameworks).
2. Generates a punchy 35–45s global English script + caption via Gemini (with curated fallback).
3. Synthesizes crisp neural voiceover (alternating en-US-AndrewNeural & en-US-AvaNeural).
4. Fetches 2 unique copyright-free Pixabay fintech/AI video clips (deduped via pixabay_seen.json).
5. Renders 9:16 vertical video with WealthPulse AI Obsidian/Emerald/Gold UI, progress bar & 2.5s CTA.
6. Publishes directly to the WealthPulse AI Facebook Page as a Reel + posts a seed engagement comment.
"""

import argparse
import asyncio
import datetime
import hashlib
import json
import os
import random
import shutil
import subprocess
import tempfile
import time
import feedparser
import requests
from PIL import Image, ImageDraw, ImageFont
from urllib.parse import quote, quote_plus

from config import (
    BASE_DIR,
    OUTPUT_DIR,
    GEMINI_API_KEY,
    PIXABAY_API_KEY,
    WEALTH_FB_PAGE_ID,
    WEALTH_FB_ACCESS_TOKEN,
    WEALTH_DAILY_TARGET,
    ENABLE_YOUTUBE_WEALTH_PUBLISH,
    WEALTH_YOUTUBE_CLIENT_ID,
    WEALTH_YOUTUBE_CLIENT_SECRET,
    WEALTH_YOUTUBE_REFRESH_TOKEN,
    WEALTH_YOUTUBE_PRIVACY_STATUS,
    VIDEO_WIDTH,
    VIDEO_HEIGHT,
    redact_url_secrets,
)
from ffmpeg_utils import get_video_encode_args
from pixabay_fetcher import _load_seen_ids, _save_seen_id, _file_sha256

WEALTH_SEEN_FILE = os.path.join(BASE_DIR, "wealth_seen_topics.json")
WEALTH_HISTORY_FILE = os.path.join(BASE_DIR, "wealth_history.json")
WEALTH_ANALYTICS_FILE = os.path.join(BASE_DIR, "wealth_analytics.json")
WEEKLY_STRATEGY_FILE = os.path.join(BASE_DIR, "weekly_strategy.json")

WEALTH_VOICES = (
    "en-US-AndrewMultilingualNeural",
    "en-US-EmmaMultilingualNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-AvaMultilingualNeural",
)

WEALTH_RSS_FEEDS = [
    ("ai_tools", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("ai_tools", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("money_habits", "https://www.cnbc.com/id/21324812/device/rss/rss.html"),
    ("investing", "https://finance.yahoo.com/news/rssindex"),
]

PILLARS = {
    "ai_tools": {
        "badge": "AI TOOL OF THE DAY",
        "queries": ["artificial intelligence", "laptop coding", "futuristic tech", "modern desk"],
    },
    "money_habits": {
        "badge": "SMART MONEY HABITS",
        "queries": ["finance money", "business laptop", "city skyline", "coffee desk"],
    },
    "investing": {
        "badge": "INVESTING & WEALTH",
        "queries": ["stock market", "business chart", "modern skyscraper", "gold coins"],
    },
    "side_hustle": {
        "badge": "AI SIDE HUSTLE",
        "queries": ["remote work", "freelancer laptop", "creative studio", "startup office"],
    },
    "mindset": {
        "badge": "WEALTH MINDSET",
        "queries": ["luxury city night", "chess strategy", "sunrise mountain", "modern architecture"],
    },
}

EVERGREEN_TOPICS = [
    ("money_habits", "The 3-Bucket Money Rule That Beats 50/30/20",
     "Most people fail at budgeting because tracking every coffee is exhausting. Instead, use the 3-bucket rule. Bucket 1 is fixed bills, capped at 50% of your income. Bucket 2 is automatic wealth, 20% transferred the day you get paid. Bucket 3 is guilt-free spending, the remaining 30%. Automate bucket 2 first, and you will build wealth without ever stressing over a spreadsheet. Save this and follow WealthPulse AI for daily money habits."),
    ("ai_tools", "3 Free AI Prompts That Save 5 Hours Every Week",
     "You do not need expensive subscriptions to work 2x faster. Try these 3 free AI prompts today. First, paste any long email thread and ask for a 3-bullet summary with action items. Second, paste your rough notes and ask AI to turn them into a clean client proposal. Third, ask AI to quiz you on any new skill for 10 minutes a day. Small daily automation compounds into 5 hours of free time every week. Save this and follow WealthPulse AI."),
    ("investing", "What Happens If You Invest $5 a Day Starting Today",
     "People think you need $10,000 to start investing. You do not. Investing just $5 a day is $150 a month. At an average historical 10% annual return, that quiet daily habit grows to over $30,000 in 10 years, and over $100,000 in 20 years. The secret is not timing the market; it is starting early and staying consistent. Follow WealthPulse AI for daily wealth tips."),
    ("side_hustle", "3 AI Skills Companies Are Paying For Right Now",
     "Want a side income from your laptop this year? Focus on 3 practical AI skills businesses actually pay for. First, turning long podcasts into short viral clips. Second, building automated customer FAQ bots for local businesses. Third, writing product descriptions and ad copy using AI workflows. Pick 1 skill, build 3 sample projects, and pitch 10 small businesses this week. Save this and follow WealthPulse AI."),
    ("mindset", "Why High Earners Still Stay Broke",
     "Making more money will never make you wealthy if your lifestyle rises at the exact same speed. When you get a 20% raise or bonus, most people immediately upgrade their car, apartment, or subscriptions. Wealthy people do the opposite: they keep living costs steady for 2 years and invest 100% of the raise. Wealth is not what you earn; it is what you keep and compound. Follow WealthPulse AI for daily mindset shifts."),
]


def _load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_today_wealth_post_count() -> int:
    today = datetime.date.today().strftime("%Y-%m-%d")
    hist = _load_json(WEALTH_HISTORY_FILE, [])
    return sum(1 for h in hist if str(h.get("timestamp", "")).startswith(today) and h.get("fb_video_id"))


def _pick_wealth_voice() -> str:
    """Rotates cleanly across high-energy neural voices, avoiding repeating the last used voice."""
    hist = _load_json(WEALTH_HISTORY_FILE, [])
    last_voice = hist[0].get("voice") if hist and isinstance(hist[0], dict) else None
    choices = [v for v in WEALTH_VOICES if v != last_voice] or list(WEALTH_VOICES)
    return random.choice(choices)


def refresh_wealth_analytics() -> dict:
    """Fetches YouTube Shorts & Facebook Reels engagement stats to rank top pillars and hooks."""
    cached = _load_json(WEALTH_ANALYTICS_FILE, {})
    hist = _load_json(WEALTH_HISTORY_FILE, [])[:15]
    if not hist:
        return cached

    yt_stats = {}
    yt_ids = [str(h["youtube_video_id"]) for h in hist if h.get("youtube_video_id")]
    if yt_ids and WEALTH_YOUTUBE_CLIENT_ID and WEALTH_YOUTUBE_CLIENT_SECRET and WEALTH_YOUTUBE_REFRESH_TOKEN:
        try:
            tok_resp = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": WEALTH_YOUTUBE_CLIENT_ID,
                    "client_secret": WEALTH_YOUTUBE_CLIENT_SECRET,
                    "refresh_token": WEALTH_YOUTUBE_REFRESH_TOKEN,
                    "grant_type": "refresh_token",
                },
                timeout=10,
            )
            access_token = tok_resp.json().get("access_token") if tok_resp.status_code == 200 else None
            if access_token:
                r = requests.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={"part": "statistics", "id": ",".join(yt_ids[:15])},
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=10,
                )
                if r.status_code == 200:
                    for item in r.json().get("items", []):
                        st = item.get("statistics", {})
                        yt_stats[item["id"]] = {
                            "views": int(st.get("viewCount", 0) or 0),
                            "likes": int(st.get("likeCount", 0) or 0),
                            "comments": int(st.get("commentCount", 0) or 0),
                        }
        except Exception:
            pass

    scored_posts = []
    pillar_totals: dict[str, list[int]] = {}
    for h in hist:
        vid_yt = h.get("youtube_video_id")
        vid_fb = h.get("fb_video_id")
        views, likes, comments = 0, 0, 0
        if vid_yt and vid_yt in yt_stats:
            views += yt_stats[vid_yt]["views"]
            likes += yt_stats[vid_yt]["likes"]
            comments += yt_stats[vid_yt]["comments"]
        if vid_fb and WEALTH_FB_ACCESS_TOKEN:
            try:
                fr = requests.get(
                    f"https://graph.facebook.com/v21.0/{vid_fb}",
                    params={"fields": "likes.summary(true),comments.summary(true)", "access_token": WEALTH_FB_ACCESS_TOKEN},
                    timeout=8,
                )
                if fr.status_code == 200:
                    fd = fr.json()
                    likes += int(((fd.get("likes") or {}).get("summary") or {}).get("total_count", 0) or 0)
                    comments += int(((fd.get("comments") or {}).get("summary") or {}).get("total_count", 0) or 0)
            except Exception:
                pass
        score = views + likes * 10 + comments * 20
        pillar = h.get("pillar", "ai_tools")
        headline = h.get("headline", "")
        scored_posts.append({"pillar": pillar, "headline": headline, "score": score, "views": views, "likes": likes, "comments": comments})
        pillar_totals.setdefault(pillar, []).append(score)

    pillar_scores = {p: round(sum(vals) / len(vals), 1) for p, vals in pillar_totals.items() if vals}
    top_pillar = max(pillar_scores, key=pillar_scores.get) if pillar_scores and max(pillar_scores.values()) > 0 else None
    ranked = sorted([p for p in scored_posts if p["score"] > 0 and p["headline"]], key=lambda x: x["score"], reverse=True)
    top_hooks = [p["headline"] for p in ranked[:3]]

    analytics = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "top_pillar": top_pillar,
        "top_hooks": top_hooks,
        "pillar_scores": pillar_scores,
        "posts": scored_posts[:10],
    }
    _save_json(WEALTH_ANALYTICS_FILE, analytics)
    return analytics


_STOPWORDS_W = {"the", "and", "for", "with", "that", "this", "your", "you", "from", "into", "how", "why", "are", "not", "can", "will", "use", "using", "that"}


def _wealth_keywords(text: str) -> set[str]:
    import re as _re
    return {w for w in _re.findall(r"[a-z0-9]{3,}", str(text or "").lower()) if w not in _STOPWORDS_W}


def _is_similar_wealth_topic(candidate_title: str, recent_titles: list[str]) -> bool:
    """Blocks exact, paraphrased, or overlapping topics against the last 60 WealthPulse posts."""
    c_kw = _wealth_keywords(candidate_title)
    if not c_kw:
        return False
    for rt in recent_titles:
        r_kw = _wealth_keywords(rt)
        if not r_kw:
            continue
        overlap = c_kw & r_kw
        union = c_kw | r_kw
        jaccard = len(overlap) / len(union) if union else 0.0
        if len(overlap) >= 3 or jaccard >= 0.42:
            return True
    return False


def _generate_fresh_playbook_topic(pillar: str, seen: set, recent_titles: list[str]) -> tuple[str, str, str] | None:
    """Generates a 100% unique, non-repeating Money/AI Playbook topic via Gemini."""
    if not GEMINI_API_KEY:
        return None
    avoid_block = "\n".join(f"- {t}" for t in recent_titles[:15]) if recent_titles else "- (none yet)"
    for _attempt in range(3):
        prompt = (
            f"You are a viral Personal Finance & AI Tools strategist for 'WealthPulse AI'.\n"
            f"Pillar: {pillar}\n"
            "Invent ONE brand-new, ultra-practical, save-worthy 60-second playbook topic (NOT corporate tech gossip).\n"
            "STRICT ANTI-DUPLICATE RULE: Do NOT repeat, rephrase, or overlap with ANY of these recently posted topics:\n"
            f"{avoid_block}\n\n"
            "Return ONLY valid JSON with keys:\n"
            '- "title": punchy 6-10 word curiosity/benefit title on a completely fresh angle\n'
            '- "context": 2-3 sentences of concrete, actionable numbers/steps for the scriptwriter.'
        )
        data = _call_gemini_json(prompt)
        if isinstance(data, dict) and data.get("title") and data.get("context"):
            t = str(data["title"]).strip()
            tid = hashlib.sha256(t.lower().encode()).hexdigest()[:12]
            if tid not in seen and not _is_similar_wealth_topic(t, recent_titles):
                return pillar, t, str(data["context"]).strip()
    return None


def fetch_fresh_topic(pillar_override: str | None = None, top_pillar: str | None = None) -> tuple[str, str, str]:
    """Returns (pillar, title, context_snippet): 100% unique actionable Money/AI Playbooks."""
    seen = set(_load_json(WEALTH_SEEN_FILE, []))
    hist = _load_json(WEALTH_HISTORY_FILE, [])
    recent_titles = [str(h.get("headline") or h.get("title") or "") for h in hist[:60] if isinstance(h, dict)]

    # 1. 100% actionable Playbooks: 80% Contrarian Money & Investing Rules, 20% AI Money Workflows
    if pillar_override and pillar_override != "auto":
        target_p = pillar_override
    elif top_pillar and random.random() < 0.55:
        target_p = top_pillar
    else:
        target_p = random.choices(
            ["money_habits", "investing", "side_hustle", "ai_tools"],
            weights=[40, 25, 15, 20],
            k=1,
        )[0]
    fresh = _generate_fresh_playbook_topic(target_p, seen, recent_titles)
    if fresh:
        return fresh

    # 2. Fallback to evergreen library (strictly unseen + non-similar first)
    pool = [t for t in EVERGREEN_TOPICS if not pillar_override or pillar_override == "auto" or t[0] == pillar_override]
    if not pool:
        pool = EVERGREEN_TOPICS
    unseen_ev = [
        t for t in pool
        if hashlib.sha256(t[1].lower().encode()).hexdigest()[:12] not in seen
        and not _is_similar_wealth_topic(t[1], recent_titles)
    ]
    chosen = random.choice(unseen_ev or pool)
    return chosen[0], chosen[1], chosen[2]


def _call_gemini_json(prompt: str):
    """Calls Gemini (via google.genai or REST API fallback) in native JSON mode."""
    if not GEMINI_API_KEY:
        return None
    models = ("gemini-3.5-flash-lite", "gemini-3.8-flash")
    for model_name in models:
        for attempt in range(2):
            raw = ""
            try:
                try:
                    import google.genai as genai
                    client = genai.Client(api_key=GEMINI_API_KEY)
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config={"response_mime_type": "application/json"},
                    )
                    raw = (resp.text or "").strip()
                except ImportError:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
                    r = requests.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": prompt}]}],
                            "generationConfig": {"responseMimeType": "application/json"},
                        },
                        timeout=30,
                    )
                    if r.status_code == 503 and attempt == 0:
                        time.sleep(2)
                        continue
                    if r.status_code != 200:
                        break
                    cands = r.json().get("candidates") or []
                    parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                    raw = "".join(p.get("text", "") for p in parts).strip()
                if not raw:
                    break
                if "```" in raw:
                    raw = raw.split("```")[1]
                    if raw.startswith("json"):
                        raw = raw[4:]
                return json.loads(raw.strip())
            except Exception as e:
                print(f"Notice: Gemini model {model_name} notice: {redact_url_secrets(e)}")
                if "503" in str(e) and attempt == 0:
                    time.sleep(2)
                    continue
                break
    return None


FLUENT_3D_BASE = "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets"
NOTO_LOTTIE_BASE = "https://fonts.gstatic.com/s/e/notoemoji/latest"

_FLUENT_TO_CODEPOINT = {
    "rocket": "1f680",
    "money bag": "1f4b0",
    "money with wings": "1f4b8",
    "chart increasing": "1f4c8",
    "bar chart": "1f4ca",
    "robot": "1f916",
    "laptop": "1f4bb",
    "mobile phone": "1f4f1",
    "alarm clock": "23f0",
    "hourglass not done": "23f3",
    "hot beverage": "2615",
    "automobile": "1f697",
    "light bulb": "1f4a1",
    "credit card": "1f4b3",
    "bank": "1f3e6",
    "trophy": "1f3c6",
    "shield": "1f6e1",
    "gem stone": "1f48e",
    "calendar": "1f4c5",
    "brain": "1f9e0",
    "direct hit": "1f3af",
    "seedling": "1f331",
    "crown": "1f451",
    "coin": "1fa99",
    "briefcase": "1f4bc",
    "books": "1f4da",
    "fire": "1f525",
    "house": "1f3e0",
    "elephant": "1f418",
    "shopping cart": "1f6d2",
    "key": "1f511",
    "locked": "1f512",
    "star": "2b50",
    "sparkles": "2728",
    "high voltage": "26a1",
}


def _emoji_to_codepoint(emoji_str: str, fallback_name: str = "") -> str:
    """Converts a Unicode emoji character to Google Noto lowercase hex codepoint (e.g. '🚀' -> '1f680')."""
    s = (emoji_str or "").strip()
    if s:
        cps = [f"{ord(ch):x}" for ch in s if ord(ch) > 127 and ord(ch) != 0xFE0F]
        if cps:
            return "_".join(cps)
    return _FLUENT_TO_CODEPOINT.get((fallback_name or "").strip().lower(), "")


def _fetch_noto_lottie(codepoint: str, dest_dir: str) -> dict | None:
    """Downloads & caches a free Google Noto Animated Emoji Lottie JSON (Apache 2.0)."""
    if not codepoint:
        return None
    os.makedirs(dest_dir, exist_ok=True)
    cache_path = os.path.join(dest_dir, f"lottie_{codepoint}.json")
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 500:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "layers" in data and "op" in data:
                return data
        except Exception:
            pass
    try:
        url = f"{NOTO_LOTTIE_BASE}/{codepoint}/lottie.json"
        r = requests.get(url, timeout=12)
        if r.status_code == 200 and len(r.content) > 500:
            data = r.json()
            if isinstance(data, dict) and "layers" in data and "op" in data:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, separators=(",", ":"))
                return data
    except Exception:
        pass
    return None


def _fluent_3d_url(name: str) -> str:
    clean = " ".join((name or "").strip().split())
    if not clean:
        clean = "Sparkles"
    folder = clean[0].upper() + clean[1:].lower()
    slug = clean.lower().replace(" ", "_").replace("-", "_")
    return f"{FLUENT_3D_BASE}/{quote(folder)}/3D/{slug}_3d.png"


def _download_fluent_3d(name: str, dest_dir: str, fallback_name: str = "Sparkles") -> str:
    """Downloads a studio-modeled Microsoft Fluent 3D PNG into dest_dir and returns ./assets/<file>."""
    os.makedirs(dest_dir, exist_ok=True)
    for candidate in (name, fallback_name, "Sparkles"):
        clean = " ".join((candidate or "").strip().split())
        if not clean:
            continue
        slug = clean.lower().replace(" ", "_").replace("-", "_")
        fname = f"fluent_{slug}.png"
        out_path = os.path.join(dest_dir, fname)
        if os.path.exists(out_path) and os.path.getsize(out_path) > 2000:
            return f"./assets/{fname}"
        try:
            r = requests.get(_fluent_3d_url(clean), timeout=12)
            if r.status_code == 200 and len(r.content) > 2000:
                with open(out_path, "wb") as f:
                    f.write(r.content)
                return f"./assets/{fname}"
        except Exception:
            continue
    return ""


def _get_recent_wealth_heroes(last_n_videos: int = 3) -> list[str]:
    """Returns hero icon names used in the last N videos so consecutive reels stay visually fresh."""
    hist = _load_json(WEALTH_HISTORY_FILE, [])[:last_n_videos]
    recent = []
    for h in hist:
        for name in (h.get("heroes") or []):
            if isinstance(name, str) and name not in recent:
                recent.append(name)
    return recent


def _direct_playbook_scenes(sentences: list[str], avoid_heroes: list[str] | None = None) -> list[dict]:
    """Asks Gemini to direct each sentence in 'Management Playbook' editorial motion-graphics style."""
    if not GEMINI_API_KEY or not sentences:
        return [{} for _ in sentences]
    numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(sentences))
    avoid_line = (
        f"Do NOT reuse these recent icons: {', '.join(avoid_heroes[:12])}.\n"
        if avoid_heroes else ""
    )
    prompt = (
        "You are an editorial motion-graphics director (like 'The Management Playbook' viral explainers).\n"
        "For EACH numbered sentence below, design a visually distinct scene—NEVER repeat the same component back-to-back.\n"
        f"{avoid_line}"
        "Return ONLY a JSON array with exact length matching the sentences. Each object must have:\n"
        '- "theme": "dark" or "light" (alternate cleanly across scenes)\n'
        '- "transition": vary across ["slide_left", "slide_right", "zoom_in", "wipe_up", "pop_scale"]\n'
        '- "title1": short punchy 2-4 word top headline line\n'
        '- "title2": short punchy 2-4 word accent headline line\n'
        '- "accent": "blue" or "amber"\n'
        '- "component": pick the BEST fit (use at least 4 DIFFERENT components across the video!):\n'
        '    * "line_chart": compounding growth curve — include "points": [{"x": "Yr 1", "y": "$1.8K"}, {"x": "Yr 10", "y": "$30K"}, {"x": "Yr 20", "y": "$100K"}] (3 points)\n'
        '    * "donut_chart": ring breakdown — include "center": "100%", "slices": [{"label": "Needs", "pct": 50, "color": "blue"}, {"label": "Wealth", "pct": 20, "color": "emerald"}, {"label": "Fun", "pct": 30, "color": "amber"}]\n'
        '    * "ui_mockup": realistic UI card — include "uiType": "prompt" or "alert", "uiTitle": "AI Prompt" (or "Auto-Transfer"), "uiBody": short 5-10 word prompt or message, "uiBadge": "+$150 ✓" (or "RUN ↵")\n'
        '    * "big_number": giant animated stat hero — include "number": "$100,000" (or "10x", "80%"), "label": short 2-4 word caption\n'
        '    * "vs_split": side-by-side comparison — include "leftTitle": "Old Way", "leftText": "3-5 words", "rightTitle": "Smart Way", "rightText": "3-5 words"\n'
        '    * "flow_steps": 3-step connected flow diagram — include "steps": ["Step 1", "Step 2", "Step 3"] (3 short 2-3 word labels)\n'
        '    * "bar_chart": horizontal bars — include "bars": [{"label": "Needs", "value": "50%", "pct": 50, "color": "blue"}, ...] (2-3 items)\n'
        '    * "checklist_card": white shadow card with checkmarks — include "items": ["Short point 1", "Short point 2"] and optional "pills": ["Day 1", "Day 2", "Day 3"]\n'
        '    * "clock_gauge": precision clock arc — include "pillLeft": "Before", "pillRight": "After"\n'
        '    * "quote_callout": editorial proof/insight card — include "quote": "8-14 word punchy insight", "tag": "KEY INSIGHT"\n'
        '    * "hero_stage": animated Lottie/3D subject — include "emoji" (1 Unicode emoji), "hero" (exact Microsoft Fluent Emoji name), "pill": short 1-2 word badge\n'
        '    * "big_takeaway": (ONLY for the final closing sentence) bold full-screen 2-tone takeaway.\n\n'
        f"Sentences:\n{numbered}"
    )
    res = _call_gemini_json(prompt)
    if isinstance(res, list) and len(res) == len(sentences):
        print(f"🎬 Gemini directed {len(res)}/{len(sentences)} Playbook Editorial scenes!")
        return [x if isinstance(x, dict) else {} for x in res]
    return [{} for _ in sentences]


def generate_wealth_script(pillar: str, title: str, context: str, top_hooks: list[str] | None = None, strategy_hint: str = "") -> dict:
    """Generates a punchy 35–45s script, caption, and debate seed comment using Gemini (with fallback)."""
    if GEMINI_API_KEY:
        hook_hint = (
            f"Our highest-performing past hooks were: {top_hooks[:3]}. Match their curiosity and punchiness while keeping this topic completely fresh.\n"
            if top_hooks else ""
        )
        strat_block = f"Weekly Insights Strategy: {strategy_hint}\n" if strategy_hint else ""
        prompt = (
            f"You are the writer for 'WealthPulse AI', a global Personal Finance & AI Tools short-video channel.\n"
            f"Topic: {title}\nContext: {context}\nPillar: {pillar}\n{hook_hint}{strat_block}\n"
            f"Return ONLY valid JSON with these keys:\n"
            f'- "headline": short punchy 5-8 word hook title\n'
            f'- "script": 85-105 words of crisp, energetic spoken English (write ALL numbers, percentages, and dollar amounts as digits like $5, 50%, $100,000, 3x; no emojis, no markdown, educational only, ends with a punchy 1-word comment trigger like "Comment YES if you would try this, and follow WealthPulse AI.")\n'
            f'- "caption": 2-line engaging Facebook Reel caption with 6 relevant hashtags including #wealthpulseai #personalfinance #aitools\n'
            f'- "seed_comment": 1-line debate/engagement question asking viewers to comment YES/NO or share their favorite tool/habit\n'
            f'- "callout_label": short 2-3 word uppercase badge (e.g. "FREE AI TOOL", "KEY STAT", "MONEY RULE")\n'
            f'- "callout_value": crisp 2-5 word headline stat or tool name (e.g. "$5/day -> $100,000" or "NotebookLM")\n'
            f'- "callout_sub": short 4-8 word explanation line under the stat'
        )
        data = _call_gemini_json(prompt)
        if isinstance(data, dict) and data.get("script") and len(data["script"].split()) >= 40:
            return data

    # Clean rotating fallback (never repeat EVERGREEN_TOPICS[0] every time)
    pillar_ev = [t for t in EVERGREEN_TOPICS if t[0] == pillar] or EVERGREEN_TOPICS
    ev_choice = random.choice(pillar_ev)
    fallback_script = context if len(context.split()) >= 50 else ev_choice[2]
    fallback_title = title if len(context.split()) >= 50 else ev_choice[1]
    return {
        "headline": fallback_title[:65],
        "script": fallback_script,
        "caption": f"💡 {fallback_title}\n\nSave this & follow @WealthPulseAI for daily money & AI tips! (Educational only)\n\n#wealthpulseai #personalfinance #aitools #wealthbuilding #moneyhabits #smartmoney",
        "seed_comment": "💬 Do you already use this habit or AI tool? Comment YES or NO below! 👇",
        "callout_label": PILLARS.get(pillar, PILLARS["ai_tools"])["badge"],
        "callout_value": fallback_title[:26],
        "callout_sub": "Save this takeaway for later",
    }


async def _tts_with_timings(text: str, voice: str, out_mp3: str) -> list[dict]:
    """Synthesizes Edge-TTS voiceover and captures exact word-boundary timestamps for subtitles."""
    import edge_tts
    comm = edge_tts.Communicate(text=text, voice=voice, rate="+4%", boundary="WordBoundary")
    timings = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                timings.append({
                    "word": chunk["text"],
                    "start": chunk["offset"] / 10_000_000.0,
                    "end": (chunk["offset"] + chunk["duration"]) / 10_000_000.0,
                })
    return timings


_STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being", "to", "of",
    "in", "on", "for", "with", "and", "or", "but", "if", "so", "at", "by", "as", "from",
    "into", "about", "than", "then", "when", "what", "how", "who", "why", "where",
    "you", "your", "yours", "it", "its", "that", "this", "these", "those", "they",
    "them", "their", "we", "our", "us", "he", "she", "his", "her", "can", "could",
    "will", "would", "should", "may", "might", "do", "does", "did", "have", "has",
    "had", "just", "not", "no", "yes", "very", "more", "most", "some", "any", "all",
    "also", "even", "only", "ever", "never", "really", "actually", "instead", "because",
}

_POWER_WORDS = {
    "ai", "free", "wealth", "wealthy", "invest", "investing", "automate", "automation",
    "compound", "compounding", "profit", "income", "habit", "habits", "save", "saving",
    "tools", "tool", "prompt", "prompts", "budget", "budgeting", "passive", "smart",
    "secret", "mistake", "broke", "rich", "future", "money", "million", "thousand",
    "hundred", "hours", "daily", "faster", "freedom", "return", "growth", "hustle",
    "skill", "skills", "business", "client", "laptop", "bucket", "rule", "focus",
}


def _create_wealth_word_subtitles(words: list[dict], total_duration: float, work_dir: str) -> str | None:
    """
    Renders ONLY impactful keywords (numbers, $ amounts, AI/finance power words) as BIG BOLD (88px)
    pop-ups synchronized to the voiceover, spaced cleanly so the video stays uncluttered and punchy.
    """
    if not words:
        return None
    sub_dir = os.path.join(work_dir, "subs")
    os.makedirs(sub_dir, exist_ok=True)

    font_sm = None
    font_lg = None
    for fp in (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if os.path.exists(fp):
            try:
                font_sm = ImageFont.truetype(fp, 74)
                font_lg = ImageFont.truetype(fp, 94)
                break
            except Exception:
                pass
    if font_lg is None:
        font_sm = font_lg = ImageFont.load_default()

    # Select only punchy keywords; numbers/currency ALWAYS pop up
    selected = []
    last_end = -2.0
    for w_item in words:
        raw = str(w_item.get("word", "")).strip()
        clean = raw.strip(".,!?;:\"'()[]")
        low = clean.lower()
        start_t = float(w_item["start"])
        has_num = any(ch.isdigit() or ch in "$%" for ch in clean)
        is_power = low in _POWER_WORDS
        if not clean or low in _STOP_WORDS:
            continue
        if not has_num and start_t < last_end + 0.5:
            continue
        if has_num and start_t < last_end and selected:
            prev = selected[-1]
            selected[-1] = (prev[0], prev[1], max(prev[1] + 0.25, start_t - 0.05), prev[3])
        if has_num or is_power or len(clean) >= 7:
            hold_end = min(total_duration - 2.6, max(float(w_item["end"]) + 0.45, start_t + 0.85))
            if hold_end > start_t + 0.25:
                selected.append((clean.upper(), start_t, hold_end, has_num or is_power))
                last_end = hold_end

    if not selected:
        return None

    playlist_path = os.path.join(sub_dir, "subs.txt")
    entries = []
    cur_t = 0.0
    blank_png = os.path.join(sub_dir, "blank.png")
    Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0)).save(blank_png, "PNG")

    # Randomized safe-zone anchor regions (x_align, y_pos) avoiding top header (<420) & bottom CTA (>1520)
    spots = [
        ("left", 500),
        ("right", 620),
        ("center", 1060),
        ("left", 1180),
        ("right", 1280),
        ("center", 560),
        ("left", 1040),
        ("right", 1140),
    ]
    random.shuffle(spots)

    def _render_floating_word(txt, fnt, color, x_align, y_pos, path):
        img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bb = draw.textbbox((0, 0), txt, font=fnt)
        tw = bb[2] - bb[0]
        margin = 76
        if x_align == "left":
            tx = margin
        elif x_align == "right":
            tx = max(margin, VIDEO_WIDTH - tw - margin)
        else:
            tx = (VIDEO_WIDTH - tw) // 2
        # Soft layered drop shadow + crisp dark outline (no background box)
        for ox, oy, alpha in ((6, 8, 160), (4, 5, 200), (0, 0, 255)):
            if ox == 0 and oy == 0:
                draw.text((tx, y_pos), txt, font=fnt, fill=color, stroke_width=4, stroke_fill=(8, 12, 22, 235))
            else:
                draw.text((tx + ox, y_pos + oy), txt, font=fnt, fill=(0, 0, 0, alpha))
        img.save(path, "PNG")

    for idx, (word_txt, start_t, end_t, is_emerald) in enumerate(selected):
        if start_t - cur_t > 0.04:
            entries.append((blank_png, start_t - cur_t))

        x_align, y_pos = spots[idx % len(spots)]
        accent = (16, 185, 129, 255) if is_emerald else (245, 158, 11, 255)
        dur = end_t - start_t

        # 2-step pop-in animation: 74px (0.08s) -> 94px (rest of duration)
        if dur > 0.18:
            p_pop = os.path.join(sub_dir, f"kw_{idx:03d}_a.png")
            p_main = os.path.join(sub_dir, f"kw_{idx:03d}_b.png")
            _render_floating_word(word_txt, font_sm, accent, x_align, y_pos + 10, p_pop)
            _render_floating_word(word_txt, font_lg, accent, x_align, y_pos, p_main)
            entries.append((p_pop, 0.08))
            entries.append((p_main, dur - 0.08))
        else:
            p_main = os.path.join(sub_dir, f"kw_{idx:03d}_b.png")
            _render_floating_word(word_txt, font_lg, accent, x_align, y_pos, p_main)
            entries.append((p_main, dur))
        cur_t = end_t

    if total_duration > cur_t:
        entries.append((blank_png, total_duration - cur_t))

    with open(playlist_path, "w", encoding="utf-8") as f:
        for p, d in entries:
            f.write(f"file '{p}'\n")
            f.write(f"duration {max(0.04, d):.3f}\n")
        if entries:
            f.write(f"file '{entries[-1][0]}'\n")
    return playlist_path


def _ffprobe_duration(path: str) -> float:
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


def fetch_fintech_videos(pillar: str, count: int = 2) -> list[str]:
    """Fetches 2 unique copyright-free Pixabay HD clips matching the fintech/AI pillar."""
    api_key = PIXABAY_API_KEY.strip() if PIXABAY_API_KEY else os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    seen = set(_load_seen_ids())
    queries = list(PILLARS.get(pillar, PILLARS["ai_tools"])["queries"])
    random.shuffle(queries)
    clips = []

    for q in queries:
        if len(clips) >= count:
            break
        try:
            url = f"https://pixabay.com/api/videos/?key={api_key}&q={quote_plus(q)}&order=popular&safesearch=true&per_page=25"
            resp = requests.get(url, timeout=12)
            if resp.status_code != 200:
                continue
            hits = [h for h in resp.json().get("hits", []) if h.get("duration", 0) >= 5 and f"wv_{h.get('id')}" not in seen]
            random.shuffle(hits)
            for h in hits[:4]:
                vids = h.get("videos", {})
                tv = vids.get("medium") or vids.get("large") or vids.get("small")
                if not tv or not tv.get("url"):
                    continue
                vid_id = h["id"]
                out_p = os.path.join(OUTPUT_DIR, f"wealth_clip_{vid_id}_{int(time.time())}.mp4")
                vr = requests.get(tv["url"], stream=True, timeout=25)
                if vr.status_code == 200:
                    with open(out_p, "wb") as f:
                        for ch in vr.iter_content(1024 * 512):
                            if ch:
                                f.write(ch)
                    if os.path.getsize(out_p) > 20000:
                        chash = _file_sha256(out_p)
                        if chash not in seen:
                            _save_seen_id(f"wv_{vid_id}")
                            _save_seen_id(chash)
                            seen.add(f"wv_{vid_id}")
                            seen.add(chash)
                            clips.append(out_p)
                            break
                        os.remove(out_p)
        except Exception as e:
            print(f"Notice: Pixabay fintech fetch notice: {redact_url_secrets(e)}")
    return clips


def _build_wealth_overlay_png(badge: str, headline: str, out_png: str) -> str:
    """Renders the WealthPulse AI Obsidian/Emerald/Gold 9:16 top header & hook card."""
    img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def _font(sz):
        for fp in (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ):
            if os.path.exists(fp):
                try:
                    return ImageFont.truetype(fp, sz)
                except Exception:
                    pass
        return ImageFont.load_default()

    # Subtle dark top band for header/headline readability (keep bottom full-bleed video)
    draw.rectangle([(0, 0), (VIDEO_WIDTH, 375)], fill=(10, 15, 30, 155))

    # Top Obsidian pill with Metallic Gold border (solid opaque)
    pill_y0, pill_y1 = 84, 168
    draw.rounded_rectangle([(64, pill_y0), (VIDEO_WIDTH - 64, pill_y1)], radius=42, fill=(10, 15, 30, 255), outline=(245, 158, 11, 255), width=3)
    f_badge = _font(30)
    b_txt = f"WEALTHPULSE AI • {badge}"
    bb = draw.textbbox((0, 0), b_txt, font=f_badge)
    pill_cy = (pill_y0 + pill_y1) // 2
    draw.text(((VIDEO_WIDTH - (bb[2] - bb[0])) // 2, pill_cy - (bb[3] + bb[1]) // 2), b_txt, font=f_badge, fill=(245, 158, 11, 255))

    # Headline hook card (wrapped to 2 lines with clean breathing room)
    f_head = _font(46)
    words = headline.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if len(test) <= 28:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    y = 205
    for ln in lines[:2]:
        lb = draw.textbbox((0, 0), ln, font=f_head)
        draw.text(((VIDEO_WIDTH - (lb[2] - lb[0])) // 2, y), ln, font=f_head, fill=(255, 255, 255, 255))
        y += 66

    img.save(out_png, "PNG")
    return out_png


def _build_wealth_cta_png(out_png: str) -> str:
    img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = None
    for fp in (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if os.path.exists(fp):
            try:
                font = ImageFont.truetype(fp, 38)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
    cta_y0, cta_y1 = VIDEO_HEIGHT - 332, VIDEO_HEIGHT - 224
    draw.rounded_rectangle([(84, cta_y0), (VIDEO_WIDTH - 84, cta_y1)], radius=54, fill=(10, 15, 30, 255), outline=(16, 185, 129, 255), width=3)
    txt = "Save this & Follow @WealthPulseAI"
    bb = draw.textbbox((0, 0), txt, font=font)
    cta_cy = (cta_y0 + cta_y1) // 2
    draw.text(((VIDEO_WIDTH - (bb[2] - bb[0])) // 2, cta_cy - (bb[3] + bb[1]) // 2), txt, font=font, fill=(255, 255, 255, 255))
    img.save(out_png, "PNG")
    return out_png


def _build_wealth_callout_png(label: str, value: str, sub_txt: str, out_png: str) -> str | None:
    """Renders the Mid-Reel Stat / Tool Callout Card with generous dynamic badge padding."""
    if not value:
        return None
    img = Image.new("RGBA", (VIDEO_WIDTH, VIDEO_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def _font(sz):
        for fp in (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ):
            if os.path.exists(fp):
                try:
                    return ImageFont.truetype(fp, sz)
                except Exception:
                    pass
        return ImageFont.load_default()

    f_lbl = _font(30)
    f_val = _font(62 if len(value) <= 20 else 48)
    f_sub = _font(30)

    cx0, cy0, cx1, cy1 = 100, 685, VIDEO_WIDTH - 100, 965
    draw.rounded_rectangle([(cx0, cy0), (cx1, cy1)], radius=36, fill=(10, 15, 30, 255), outline=(16, 185, 129, 255), width=4)

    # Dynamic-width solid gold badge pill with crisp dark navy text
    lbl_clean = (label or "KEY TAKEAWAY").upper()[:24]
    lb = draw.textbbox((0, 0), lbl_clean, font=f_lbl)
    lbl_w = lb[2] - lb[0]
    pill_half_w = min(380, (lbl_w // 2) + 42)
    draw.rounded_rectangle(
        [(VIDEO_WIDTH // 2 - pill_half_w, cy0 + 28), (VIDEO_WIDTH // 2 + pill_half_w, cy0 + 82)],
        radius=26, fill=(245, 158, 11, 255), outline=(245, 158, 11, 255), width=2
    )
    draw.text(((VIDEO_WIDTH - lbl_w) // 2, cy0 + 55 - (lb[3] + lb[1]) // 2), lbl_clean, font=f_lbl, fill=(10, 15, 30, 255))

    val_clean = value.strip()[:30]
    vb = draw.textbbox((0, 0), val_clean, font=f_val)
    draw.text(((VIDEO_WIDTH - (vb[2] - vb[0])) // 2, cy0 + 150 - (vb[3] + vb[1]) // 2), val_clean, font=f_val, fill=(16, 185, 129, 255))

    if sub_txt:
        sub_clean = sub_txt.strip()[:44]
        sb = draw.textbbox((0, 0), sub_clean, font=f_sub)
        draw.text(((VIDEO_WIDTH - (sb[2] - sb[0])) // 2, cy0 + 226 - (sb[3] + sb[1]) // 2), sub_clean, font=f_sub, fill=(203, 213, 225, 245))

    img.save(out_png, "PNG")
    return out_png


def _align_sentence_word_timings(raw_sents: list[str], word_timings: list[dict] | None, total_dur: float) -> list[tuple[float, float, list[dict]]]:
    """Aligns edge-tts WordBoundary timings to each sentence and its display words."""
    import re as _re
    total_words = max(1, sum(len(s.split()) for s in raw_sents))
    usable_dur = max(4.0, total_dur - 2.6)
    wt = word_timings or []

    def _norm(tok: str) -> str:
        return _re.sub(r"[^a-z0-9]", "", (tok or "").lower())

    aligned = []
    wt_idx = 0
    prop_t = 0.2

    for sent in raw_sents:
        disp_words = sent.split()
        w_cnt = max(1, len(disp_words))
        seg_dur = usable_dur * (w_cnt / total_words)
        fallback_start = prop_t
        fallback_end = min(total_dur - 0.35, prop_t + seg_dur)
        prop_t = fallback_end

        timed_words = []
        for w in disp_words:
            nw = _norm(w)
            matched = None
            if wt and wt_idx < len(wt):
                for look in range(min(4, len(wt) - wt_idx)):
                    cand = wt[wt_idx + look]
                    nc = _norm(cand.get("word", ""))
                    if nc and nw and (nc == nw or nw.startswith(nc) or nc.startswith(nw)):
                        matched = cand
                        wt_idx = wt_idx + look + 1
                        break
            if matched is not None:
                timed_words.append({
                    "text": w,
                    "start": round(float(matched["start"]), 3),
                    "end": round(max(float(matched["end"]), float(matched["start"]) + 0.12), 3),
                })
            else:
                timed_words.append({"text": w, "start": None, "end": None})

        # Interpolate any unmatched words smoothly
        known = [i for i, tw in enumerate(timed_words) if tw["start"] is not None]
        if known:
            s_start = timed_words[known[0]]["start"]
            s_end = timed_words[known[-1]]["end"]
            for i, tw in enumerate(timed_words):
                if tw["start"] is None:
                    prev_k = next((k for k in reversed(known) if k < i), None)
                    next_k = next((k for k in known if k > i), None)
                    if prev_k is not None and next_k is not None:
                        frac = (i - prev_k) / max(1, next_k - prev_k)
                        t0 = timed_words[prev_k]["end"]
                        t1 = timed_words[next_k]["start"]
                        est = t0 + frac * max(0.05, t1 - t0)
                    elif prev_k is not None:
                        est = timed_words[prev_k]["end"] + 0.04
                    else:
                        est = max(0.12, timed_words[next_k]["start"] - 0.14 * (next_k - i))
                    tw["start"] = round(est, 3)
                    tw["end"] = round(est + 0.18, 3)
            aligned.append((s_start, s_end, timed_words))
        else:
            step = max(0.08, (fallback_end - fallback_start) / w_cnt)
            for i, tw in enumerate(timed_words):
                tw["start"] = round(fallback_start + i * step, 3)
                tw["end"] = round(fallback_start + (i + 1) * step, 3)
            aligned.append((fallback_start, fallback_end, timed_words))

    # Enforce monotonic, non-overlapping scene boundaries
    result = []
    prev_end = 0.12
    for idx, (s_start, s_end, tws) in enumerate(aligned):
        st = max(0.12, s_start) if idx == 0 else max(prev_end, s_start)
        if idx + 1 < len(aligned):
            next_st = aligned[idx + 1][0]
            en = max(st + 0.6, min(total_dur - 0.35, next_st))
        else:
            en = max(st + 0.6, min(total_dur - 0.35, s_end + 0.35))
        prev_end = en
        result.append((round(st, 2), round(en, 2), tws))
    return result


def _build_scene_sfx_track(timestamps: list[float], total_dur: float, work_dir: str) -> str | None:
    """Synthesizes a clean subtle pop/whoosh SFX WAV at each scene transition."""
    if not timestamps or total_dur <= 1.0:
        return None
    try:
        import math
        import struct
        import wave

        sr = 44100
        n_samples = int(sr * total_dur)
        buf = [0.0] * n_samples
        sfx_dur = 0.14
        sfx_len = int(sr * sfx_dur)
        rng = random.Random(42)

        for ts in timestamps:
            if ts < 0.25 or ts > total_dur - 0.3:
                continue
            start_i = int(ts * sr)
            for k in range(sfx_len):
                pos = start_i + k
                if pos >= n_samples:
                    break
                u = k / float(sfx_len)
                # Smooth attack + exponential decay envelope
                env = min(1.0, u / 0.12) * math.exp(-5.5 * u)
                # Subtle rising chime 440Hz -> 820Hz
                freq = 440.0 + 380.0 * u
                tone = math.sin(2.0 * math.pi * freq * (k / float(sr))) * 0.14
                # Soft air whoosh texture
                whoosh = (rng.uniform(-1.0, 1.0)) * 0.03 * math.sin(math.pi * u)
                buf[pos] += (tone + whoosh) * env

        out_wav = os.path.join(work_dir, "sfx_track.wav")
        with wave.open(out_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            frames = bytearray()
            for s in buf:
                v = max(-32767, min(32767, int(s * 32767.0)))
                frames.extend(struct.pack("<h", v))
            wf.writeframes(bytes(frames))
        return out_wav
    except Exception as e:
        print(f"Notice: SFX track generation skipped ({e})")
        return None


def _build_sentence_scenes(script: str, word_timings: list[dict] | None, total_dur: float, assets_dir: str = "") -> list[dict]:
    """Splits the script into sentences and maps each sentence to Noto Animated Lottie + Fluent 3D assets."""
    import re as _re
    raw_sents = [s.strip() for s in _re.split(r'(?<=[.!?])\s+', (script or "").strip()) if s.strip()]
    if not raw_sents:
        return []

    aligned_timings = _align_sentence_word_timings(raw_sents, word_timings, total_dur)
    scenes = []

    recent_heroes = _get_recent_wealth_heroes(last_n_videos=3)
    directed = _direct_playbook_scenes(raw_sents, avoid_heroes=recent_heroes)
    fallback_map = {
        "buckets": "Money bag", "mobile": "Mobile phone", "ai": "Robot",
        "laptop": "Laptop", "chart": "Chart increasing", "wallet": "Credit card",
        "brain": "Light bulb", "clock": "Alarm clock", "shield": "Shield", "rocket": "Rocket",
    }

    prev_graphic = None
    used_heroes = set()
    recent_lower = {h.lower() for h in recent_heroes}
    unique_pool = [
        "Compass", "Direct hit", "Telescope", "Potted plant", "Gem stone", "Trophy",
        "Key", "Magnet", "Balance scale", "Puzzle piece", "Crown", "Books",
        "Briefcase", "Battery", "Light bulb", "Brain", "Shield", "Calendar",
        "House", "Automobile", "Airplane", "Hot beverage", "Bank", "Coin",
        "Money bag", "Chart increasing", "Rocket", "Robot", "Laptop", "Alarm clock",
    ]
    random.shuffle(unique_pool)
    for idx, sent in enumerate(raw_sents):
        cur_t, end_t, timed_words = aligned_timings[idx]
        low = sent.lower()

        # Score specific concepts first so words like "day" or "year" don't hijack investing/AI sentences
        rules = [
            ("buckets", ("bucket", "50%", "20%", "30%", "budget", "rule", "split")),
            ("mobile", ("phone", "mobile", "app", "ring", "call", "notification", "scroll", "screen")),
            ("ai", ("ai", "prompt", "tool", "automate", "bot", "chatgpt", "workflow")),
            ("laptop", ("laptop", "remote", "freelance", "email", "client", "side", "hustle", "work", "code")),
            ("chart", ("compound", "return", "grow", "grows", "stock", "market", "invest", "investing", "$30,000", "$100,000", "million", "thousand")),
            ("wallet", ("spend", "coffee", "car", "upgrade", "broke", "subscription", "bill", "lifestyle", "pay", "$5", "$150", "$10,000")),
            ("brain", ("secret", "mindset", "stress", "habit", "focus", "learn", "skill", "quiz", "think", "consistent")),
            ("clock", ("time", "timing", "hour", "hours", "minute", "early", "wait", "waiting", "fast", "morning")),
            ("shield", ("save", "saving", "safe", "protect", "keep", "guard", "wealth", "money", "income", "earn", "raise")),
            ("rocket", ("follow", "start", "starting", "launch", "boost", "freedom", "today")),
        ]

        # Pick highest-scoring graphic (avoiding repeating the exact same graphic back-to-back)
        scored = []
        for g_name, kws in rules:
            hits = sum(1 for k in kws if k in low)
            if hits > 0:
                scored.append((hits, g_name))
        scored.sort(key=lambda x: x[0], reverse=True)

        graphic = None
        for _, g_name in scored:
            if g_name != prev_graphic:
                graphic = g_name
                break
        if not graphic:
            fallback_cycle = [g for g in ("chart", "ai", "shield", "clock", "wallet", "rocket") if g != prev_graphic]
            graphic = fallback_cycle[idx % len(fallback_cycle)]
        prev_graphic = graphic

        # Extract any prominent number/stat in the sentence for the top-right stat chip
        m_stat = _re.search(r'(\$[0-9,]+(?:\.[0-9]+)?|\b\d+(?:\.\d+)?[%xX]\b)', sent)
        stat_val = m_stat.group(1).upper() if m_stat else ""

        pick = directed[idx] if idx < len(directed) else {}
        fb_hero = fallback_map.get(graphic, "Rocket")
        raw_hero = (pick.get("hero") or fb_hero).strip()
        if raw_hero.lower() in used_heroes or (not pick.get("hero") and raw_hero.lower() in recent_lower):
            raw_hero = next((u for u in unique_pool if u.lower() not in used_heroes and u.lower() not in recent_lower), None) \
                or next((u for u in unique_pool if u.lower() not in used_heroes), fb_hero)
        used_heroes.add(raw_hero.lower())

        raw_comp = pick.get("component")
        if isinstance(raw_comp, dict):
            comp = str(raw_comp.get("type") or raw_comp.get("name") or "").strip().lower()
            for k, v in raw_comp.items():
                if k not in pick or not pick.get(k):
                    pick[k] = v
        else:
            comp = str(raw_comp or "").strip().lower()
        valid_comps = (
            "bar_chart", "checklist_card", "clock_gauge", "hero_stage", "big_takeaway",
            "vs_split", "big_number", "flow_steps", "quote_callout",
            "line_chart", "donut_chart", "ui_mockup",
        )
        if comp not in valid_comps:
            if idx == len(raw_sents) - 1:
                comp = "big_takeaway"
            elif stat_val:
                comp = "big_number"
            elif graphic in ("clock",):
                comp = "clock_gauge"
            elif graphic in ("buckets", "chart"):
                comp = "bar_chart"
            else:
                comp = "hero_stage"

        transitions = ("slide_left", "zoom_in", "slide_right", "wipe_up", "pop_scale")
        trans = pick.get("transition") if pick.get("transition") in transitions else transitions[idx % len(transitions)]

        theme = pick.get("theme") if pick.get("theme") in ("dark", "light") else ("dark" if idx % 2 == 0 else "light")
        accent = pick.get("accent") if pick.get("accent") in ("blue", "amber") else ("blue" if idx % 2 == 0 else "amber")
        words_raw = sent.split()
        t1 = (pick.get("title1") or " ".join(words_raw[:3])).strip()
        t2 = (pick.get("title2") or " ".join(words_raw[3:6])).strip()

        cp = _emoji_to_codepoint(pick.get("emoji") or "", fallback_name=raw_hero)
        lottie_data = _fetch_noto_lottie(cp, assets_dir) if (assets_dir and cp and comp == "hero_stage") else None
        hero_img = _download_fluent_3d(raw_hero, assets_dir, fallback_name=fb_hero) if (assets_dir and comp == "hero_stage") else ""

        scenes.append({
            "stat": stat_val,
            "graphic": graphic,
            "component": comp,
            "transition": trans,
            "theme": theme,
            "accent": accent,
            "title1": t1,
            "title2": t2,
            "bars": pick.get("bars") or [],
            "items": pick.get("items") or [],
            "pills": pick.get("pills") or [],
            "pill": (pick.get("pill") or stat_val or "").strip(),
            "pillLeft": (pick.get("pillLeft") or "").strip(),
            "pillRight": (pick.get("pillRight") or "").strip(),
            "number": (pick.get("number") or stat_val or "10x").strip(),
            "label": (pick.get("label") or "").strip(),
            "leftTitle": (pick.get("leftTitle") or "Old Way").strip(),
            "leftText": (pick.get("leftText") or "").strip(),
            "rightTitle": (pick.get("rightTitle") or "Smart Way").strip(),
            "rightText": (pick.get("rightText") or "").strip(),
            "steps": pick.get("steps") or [],
            "quote": (pick.get("quote") or "").strip(),
            "tag": (pick.get("tag") or "KEY INSIGHT").strip(),
            "points": pick.get("points") or [],
            "center": (pick.get("center") or "100%").strip(),
            "slices": pick.get("slices") or [],
            "uiType": (pick.get("uiType") or "prompt").strip().lower(),
            "uiTitle": (pick.get("uiTitle") or "AI Assistant").strip(),
            "uiBody": (pick.get("uiBody") or "").strip(),
            "uiBadge": (pick.get("uiBadge") or "ACTIVE ✓").strip(),
            "heroName": raw_hero,
            "lottieData": lottie_data,
            "heroImg": hero_img,
            "text": sent,
            "words": timed_words,
            "start": cur_t,
            "end": end_t,
        })
    return scenes


def render_wealth_reel_hyperframes(audio_path: str, duration: float, badge: str, headline: str, out_video: str,
                                   word_timings: list[dict] | None = None, callout: tuple[str, str, str] | None = None,
                                   script: str = "", pillar: str = "ai_tools", seed_comment: str = "",
                                   used_heroes_out: list[str] | None = None) -> str | None:
    """
    Renders a studio-grade animated 9:16 WealthPulse AI motion-graphics reel using Hyperframes
    with a dedicated animated Lottie/3D scene for every sentence, then muxes voiceover + BGM + SFX.
    """
    hf_dir = os.path.join(BASE_DIR, "wealth_hyperframes")
    if not (os.path.isdir(hf_dir) and shutil.which("npx")):
        return None

    total_dur = max(8.0, round(duration + 0.35, 2))
    assets_dir = os.path.join(hf_dir, "assets")
    scenes = _build_sentence_scenes(script, word_timings, total_dur, assets_dir=assets_dir)
    if used_heroes_out is not None:
        used_heroes_out.extend(s.get("heroName") for s in scenes if s.get("heroName"))

    # Append a 2.0-second "Save This" Cheat-Sheet freeze-frame summary card at the end
    cheat_items = [
        (s.get("label") or s.get("text", "")[:34]).strip()
        for s in scenes[:3]
        if (s.get("label") or s.get("text"))
    ]
    if cheat_items:
        end_card_start = total_dur
        total_dur = round(total_dur + 2.0, 2)
        scenes.append({
            "component": "checklist_card",
            "label": "SAVE THIS CHEAT SHEET",
            "sub": "Agree or Disagree? Comment YES or NO! 👇",
            "items": cheat_items,
            "transition": "zoom",
            "text": "Do you agree or disagree? Comment YES or NO!",
            "words": [],
            "start": end_card_start,
            "end": total_dur,
        })

    callout_obj = None
    if callout and len(callout) >= 2 and str(callout[1] or "").strip():
        callout_obj = {
            "label": str(callout[0] or "KEY TAKEAWAY").strip(),
            "value": str(callout[1]).strip(),
            "sub": str(callout[2] or "").strip() if len(callout) > 2 else "",
        }

    ep_num = f"{(len(_load_json(WEALTH_HISTORY_FILE, [])) + 1):02d}"
    palette_name = random.choice(["royal_purple", "indigo_coral", "royal_purple", "slate_emerald"])
    reel_payload = {
        "duration": total_dur,
        "episode": ep_num,
        "palette": palette_name,
        "pillar": pillar,
        "badge": badge,
        "headline": headline,
        "callout": callout_obj,
        "seedComment": (seed_comment or "").strip(),
        "scenes": scenes,
    }
    data_js_path = os.path.join(hf_dir, "reel_data.js")
    with open(data_js_path, "w", encoding="utf-8") as f:
        f.write("window.REEL_DATA = " + json.dumps(reel_payload, ensure_ascii=False, indent=2) + ";\n")

    # Sync static data-duration in index.html so Hyperframes compiles the exact audio duration
    index_html_path = os.path.join(hf_dir, "index.html")
    if os.path.exists(index_html_path):
        import re as _re
        with open(index_html_path, "r", encoding="utf-8") as f:
            html_src = f.read()
        html_src = _re.sub(r'data-duration="[^"]+"', f'data-duration="{total_dur:.2f}"', html_src, count=1)
        with open(index_html_path, "w", encoding="utf-8") as f:
            f.write(html_src)

    raw_hf_mp4 = os.path.join(os.path.dirname(out_video), "hf_visual.mp4")
    try:
        print(f"✨ Rendering WealthPulse AI with Hyperframes ({total_dur:.1f}s, {len(scenes)} animated sentence scenes)...")
        subprocess.run(
            ["npx", "--yes", "hyperframes@0.10.58", "render", "--output", raw_hf_mp4],
            cwd=hf_dir,
            check=True,
            timeout=600,
        )
        if not (os.path.exists(raw_hf_mp4) and os.path.getsize(raw_hf_mp4) > 50000):
            return None

        # Mux Hyperframes animated video with Edge-TTS voiceover + soft sidechain-ducked action BGM + transition SFX
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        action_bg = os.path.join(BASE_DIR, "assets", "audio", "wealth_action_bg.mp3")
        bg_music = action_bg if (os.path.exists(action_bg) and os.path.getsize(action_bg) > 50000) else os.path.join(BASE_DIR, "assets", "audio", "news_bg.mp3")
        sfx_wav = _build_scene_sfx_track([0.05] + [s["start"] for s in scenes[1:]], total_dur, os.path.dirname(out_video))
        has_bgm = os.path.exists(bg_music) and os.path.getsize(bg_music) > 50000
        has_sfx = bool(sfx_wav and os.path.exists(sfx_wav) and os.path.getsize(sfx_wav) > 1000)

        if has_bgm and has_sfx:
            a_filter = (
                f"[1:a]volume=1.0,asplit=2[av1][av2];"
                f"[2:a]volume=0.06,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
                f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
                f"[av2][ducked][3:a]amix=inputs=3:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", audio_path, "-stream_loop", "-1", "-i", bg_music, "-i", sfx_wav,
                "-filter_complex", a_filter, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        elif has_bgm:
            a_filter = (
                f"[1:a]volume=1.0,asplit=2[av1][av2];"
                f"[2:a]volume=0.06,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
                f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
                f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", audio_path, "-stream_loop", "-1", "-i", bg_music,
                "-filter_complex", a_filter, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        elif has_sfx:
            a_filter = "[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", audio_path, "-i", sfx_wav,
                "-filter_complex", a_filter, "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-i", raw_hf_mp4, "-i", audio_path,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
            ]
        subprocess.run(cmd, check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out_video
    except Exception as e:
        print(f"Notice: Hyperframes render fallback triggered ({e}); using FFmpeg+Pixabay renderer.")
        return None


def render_wealth_reel(clips: list[str], audio_path: str, duration: float, badge: str, headline: str, out_video: str,
                       word_timings: list[dict] | None = None, callout: tuple[str, str, str] | None = None) -> str:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    fps = 25
    total_dur = max(8.0, duration + 0.35)
    work_dir = os.path.dirname(out_video)
    header_png = _build_wealth_overlay_png(badge, headline, os.path.join(work_dir, "wealth_header.png"))
    cta_png = _build_wealth_cta_png(os.path.join(work_dir, "wealth_cta.png"))
    callout_png = _build_wealth_callout_png(*callout, os.path.join(work_dir, "wealth_callout.png")) if callout else None
    sub_playlist = _create_wealth_word_subtitles(word_timings or [], total_dur, work_dir)

    input_args = []
    filter_parts = []
    if clips:
        n = len(clips)
        seg = total_dur / n
        concat_in = ""
        for i, c in enumerate(clips):
            input_args.extend(["-stream_loop", "-1", "-t", f"{seg:.2f}", "-i", c])
            fade = ",fade=t=in:st=0:d=0.4" if i > 0 else ""
            filter_parts.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"fps={fps},setsar=1,eq=contrast=1.06:saturation=1.08{fade}[v{i}];"
            )
            concat_in += f"[v{i}]"
        filter_parts.append(f"{concat_in}concat=n={n}:v=1:a=0[vbg];")
        base_idx = n
    else:
        input_args = ["-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", f"color=c=#0A0F1E:s=1080x1920:r={fps}"]
        filter_parts.append("[0:v]setsar=1[vbg];")
        base_idx = 1

    header_idx = base_idx
    cta_idx = base_idx + 1
    voice_idx = base_idx + 2
    next_idx = base_idx + 3
    extra = ["-i", header_png, "-i", cta_png, "-i", audio_path]

    sub_idx = None
    if sub_playlist and os.path.exists(sub_playlist):
        extra.extend(["-f", "concat", "-safe", "0", "-i", sub_playlist])
        sub_idx = next_idx
        next_idx += 1

    callout_idx = None
    if callout_png and os.path.exists(callout_png):
        extra.extend(["-i", callout_png])
        callout_idx = next_idx
        next_idx += 1

    action_bg = os.path.join(BASE_DIR, "assets", "audio", "wealth_action_bg.mp3")
    bg_music = action_bg if (os.path.exists(action_bg) and os.path.getsize(action_bg) > 50000) else os.path.join(BASE_DIR, "assets", "audio", "news_bg.mp3")
    bg_idx = None
    if os.path.exists(bg_music) and os.path.getsize(bg_music) > 50000:
        extra.extend(["-stream_loop", "-1", "-i", bg_music])
        bg_idx = next_idx
        next_idx += 1

    cta_start = max(0.0, total_dur - 2.5)
    v_cur = "[vbg]"
    v_filter = "".join(filter_parts) + f"{v_cur}[{header_idx}:v]overlay=0:0[vhdr];"
    v_cur = "[vhdr]"
    if callout_idx is not None:
        c_start = max(3.0, total_dur * 0.36)
        c_end = min(cta_start - 0.5, c_start + 6.0)
        if c_end > c_start + 1.0:
            v_filter += f"{v_cur}[{callout_idx}:v]overlay=0:0:enable='between(t,{c_start:.2f},{c_end:.2f})'[vcall];"
            v_cur = "[vcall]"
    if sub_idx is not None:
        v_filter += f"{v_cur}[{sub_idx}:v]overlay=0:0[vsub];"
        v_cur = "[vsub]"
    v_filter += (
        f"{v_cur}[{cta_idx}:v]overlay=0:0:enable='gte(t,{cta_start:.2f})'[vcta];"
        f"color=c=#10B981:s=1080x12:r={fps}[vpbar];"
        f"[vcta][vpbar]overlay=x='-W+(W*t/{total_dur:.2f})':y=H-12:shortest=1[vout]"
    )

    if bg_idx is not None:
        a_filter = (
            f";[{voice_idx}:a]volume=1.0,asplit=2[av1][av2];"
            f"[{bg_idx}:a]volume=0.06,afade=t=out:st={max(0.0, total_dur - 2.0):.2f}:d=2.0[abg];"
            f"[abg][av1]sidechaincompress=threshold=0.035:ratio=4.0:attack=60:release=350[ducked];"
            f"[av2][ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
        )
        audio_map = "[aout]"
    else:
        a_filter = ""
        audio_map = f"{voice_idx}:a"

    cmd = [
        ffmpeg, "-y", "-threads", "0", *input_args, *extra,
        "-filter_complex", v_filter + a_filter,
        "-map", "[vout]", "-map", audio_map,
        *get_video_encode_args(), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-t", f"{total_dur:.2f}", "-movflags", "+faststart", out_video
    ]
    subprocess.run(cmd, check=True, timeout=240, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_video


def publish_wealth_reel_to_youtube(video_path: str, headline: str, caption: str) -> dict:
    """Uploads the 9:16 WealthPulse AI Reel to YouTube Shorts via YouTube Data API v3."""
    if not (WEALTH_YOUTUBE_CLIENT_ID and WEALTH_YOUTUBE_CLIENT_SECRET and WEALTH_YOUTUBE_REFRESH_TOKEN):
        return {"success": False, "error": "WealthPulse AI YouTube credentials not configured."}
    try:
        tok_resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": WEALTH_YOUTUBE_CLIENT_ID,
                "client_secret": WEALTH_YOUTUBE_CLIENT_SECRET,
                "refresh_token": WEALTH_YOUTUBE_REFRESH_TOKEN,
                "grant_type": "refresh_token",
            },
            timeout=15,
        )
        if tok_resp.status_code != 200:
            return {"success": False, "error": f"OAuth refresh failed: {tok_resp.status_code}"}
        access_token = tok_resp.json().get("access_token")
        if not access_token:
            return {"success": False, "error": "No access_token returned."}

        title = f"{headline[:85]} #Shorts"
        music_credit = '\n\nMusic: "Raving Energy (faster)" Kevin MacLeod (incompetech.com) | CC BY 4.0'
        metadata = {
            "snippet": {
                "title": title[:100],
                "description": (caption[:4400] + music_credit)[:4500],
                "tags": ["personalfinance", "aitools", "wealthpulseai", "shorts", "moneyhabits", "investing"],
                "categoryId": "27",  # Education
            },
            "status": {
                "privacyStatus": WEALTH_YOUTUBE_PRIVACY_STATUS or "public",
                "selfDeclaredMadeForKids": False,
            },
        }
        init_resp = requests.post(
            "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(os.path.getsize(video_path)),
                "X-Upload-Content-Type": "video/mp4",
            },
            json=metadata,
            timeout=20,
        )
        upload_url = init_resp.headers.get("Location")
        if init_resp.status_code not in (200, 201) or not upload_url:
            return {"success": False, "error": f"YouTube init failed ({init_resp.status_code}): {init_resp.text[:200]}"}

        with open(video_path, "rb") as vf:
            up_resp = requests.put(
                upload_url,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "video/mp4"},
                data=vf,
                timeout=180,
            )
        if up_resp.status_code in (200, 201):
            vid_id = up_resp.json().get("id")
            return {"success": True, "video_id": vid_id, "url": f"https://youtube.com/shorts/{vid_id}"}
        return {"success": False, "error": f"YouTube upload failed ({up_resp.status_code}): {up_resp.text[:200]}"}
    except Exception as e:
        return {"success": False, "error": redact_url_secrets(e)}


def publish_wealth_reel_to_facebook(video_path: str, caption: str, seed_comment: str = "") -> dict:
    if not WEALTH_FB_PAGE_ID or not WEALTH_FB_ACCESS_TOKEN:
        return {"success": False, "error": "Missing WEALTH_FB_PAGE_ID or WEALTH_FB_ACCESS_TOKEN"}
    base = f"https://graph.facebook.com/v21.0/{WEALTH_FB_PAGE_ID}/video_reels"
    try:
        # 1. Start upload session
        r1 = requests.post(base, data={"upload_phase": "start", "access_token": WEALTH_FB_ACCESS_TOKEN}, timeout=20).json()
        vid_id = r1.get("video_id")
        upload_url = r1.get("upload_url")
        if not vid_id or not upload_url:
            return {"success": False, "error": redact_url_secrets(str(r1))}

        # 2. Upload binary video
        fsize = os.path.getsize(video_path)
        with open(video_path, "rb") as vf:
            r2 = requests.post(
                upload_url,
                headers={"Authorization": f"OAuth {WEALTH_FB_ACCESS_TOKEN}", "offset": "0", "file_size": str(fsize)},
                data=vf,
                timeout=120,
            )
        if r2.status_code not in (200, 201):
            return {"success": False, "error": f"Upload failed ({r2.status_code})"}

        # 3. Finish & Publish
        r3 = requests.post(
            base,
            data={
                "upload_phase": "finish",
                "video_id": vid_id,
                "video_state": "PUBLISHED",
                "description": caption[:2200],
                "access_token": WEALTH_FB_ACCESS_TOKEN,
            },
            timeout=30,
        ).json()
        if not r3.get("success"):
            return {"success": False, "error": redact_url_secrets(str(r3))}

        # 4. Post seed engagement comment
        if seed_comment:
            try:
                requests.post(
                    f"https://graph.facebook.com/v21.0/{vid_id}/comments",
                    data={"message": seed_comment, "access_token": WEALTH_FB_ACCESS_TOKEN},
                    timeout=15,
                )
            except Exception:
                pass
        return {"success": True, "video_id": vid_id, "url": f"https://www.facebook.com/reel/{vid_id}/"}
    except Exception as e:
        return {"success": False, "error": redact_url_secrets(e)}


def run_wealth_cycle(pillar: str = "auto", dry_run: bool = False, force: bool = False) -> dict:
    if not force and not dry_run:
        cnt = get_today_wealth_post_count()
        if cnt >= WEALTH_DAILY_TARGET:
            print(f"💰 WealthPulse AI daily target reached ({cnt}/{WEALTH_DAILY_TARGET}). Skipping.")
            return {"success": True, "skipped": True}

    analytics = _load_json(WEALTH_ANALYTICS_FILE, {}) if dry_run else refresh_wealth_analytics()
    weekly_strat = (_load_json(WEEKLY_STRATEGY_FILE, {}) or {}).get("wealth") or {}
    strat_pillars = weekly_strat.get("top_pillars") or []
    top_pillar = (strat_pillars[0] if strat_pillars else None) or (analytics.get("top_pillar") if isinstance(analytics, dict) else None)
    top_hooks = (weekly_strat.get("top_hooks") or []) or (analytics.get("top_hooks") if isinstance(analytics, dict) else None)
    strategy_hint = " ".join(filter(None, [
        weekly_strat.get("winning_hook_formula", ""),
        weekly_strat.get("avoid_angles", ""),
        "; ".join(weekly_strat.get("content_directives") or []),
    ])).strip()

    chosen_pillar, raw_title, ctx = fetch_fresh_topic(pillar, top_pillar=top_pillar)
    pinfo = PILLARS.get(chosen_pillar, PILLARS["ai_tools"])
    story = generate_wealth_script(chosen_pillar, raw_title, ctx, top_hooks=top_hooks, strategy_hint=strategy_hint)
    headline = story["headline"]
    script = story["script"]
    caption = story["caption"]
    seed_comment = story.get("seed_comment", "")
    chosen_voice = _pick_wealth_voice()

    print(f"\n💰 ========================================================")
    print(f"💰 WealthPulse AI Pipeline: {pinfo['badge']} | {headline} ({chosen_voice})")
    print(f"💰 ========================================================\n")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="wealth_reel_") as work_dir:
        audio_mp3 = os.path.join(work_dir, "voice.mp3")
        word_timings = asyncio.run(_tts_with_timings(script, chosen_voice, audio_mp3))
        dur = _ffprobe_duration(audio_mp3)
        out_video = os.path.join(work_dir, f"wealth_reel_{int(time.time())}.mp4")
        callout = (
            story.get("callout_label", pinfo["badge"]),
            story.get("callout_value", ""),
            story.get("callout_sub", ""),
        )
        used_heroes: list[str] = []
        hf_out = render_wealth_reel_hyperframes(
            audio_mp3, dur, pinfo["badge"], headline, out_video,
            word_timings=word_timings, callout=callout, script=script, pillar=chosen_pillar,
            seed_comment=seed_comment, used_heroes_out=used_heroes
        )
        if not hf_out:
            return {"success": False, "error": "WealthPulse AI Hyperframes render failed (old FFmpeg fallback disabled)."}

        if dry_run:
            saved = os.path.join(OUTPUT_DIR, os.path.basename(out_video))
            shutil.copyfile(out_video, saved)
            print(f"🧪 Dry-run complete! Saved: {saved}")
            return {"success": True, "dry_run": True, "video_path": saved}

        fb = publish_wealth_reel_to_facebook(out_video, caption, seed_comment)
        yt = None
        if ENABLE_YOUTUBE_WEALTH_PUBLISH:
            yt = publish_wealth_reel_to_youtube(out_video, headline, caption)
            if yt.get("success"):
                print(f"📺 Published WealthPulse AI Short to YouTube: {yt.get('url')}")
            else:
                print(f"⚠️ WealthPulse AI YouTube Shorts notice: {yt.get('error')}")

        if fb.get("success") or (yt and yt.get("success")):
            if fb.get("success"):
                print(f"🎉 Published WealthPulse AI Reel to Facebook: {fb.get('url')}")
            seen = _load_json(WEALTH_SEEN_FILE, [])
            tid = hashlib.sha256(raw_title.lower().encode()).hexdigest()[:12]
            if tid not in seen:
                seen.append(tid)
                _save_json(WEALTH_SEEN_FILE, seen[-500:])
            hist = _load_json(WEALTH_HISTORY_FILE, [])
            hist.insert(0, {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "pillar": chosen_pillar,
                "headline": headline,
                "voice": chosen_voice,
                "heroes": used_heroes,
                "fb_video_id": fb.get("video_id"),
                "fb_reel_url": fb.get("url"),
                "youtube_video_id": yt.get("video_id") if yt else None,
                "youtube_url": yt.get("url") if yt else None,
            })
            _save_json(WEALTH_HISTORY_FILE, hist[:30])
            return {"success": True, "fb": fb, "yt": yt}
        print(f"⚠️ WealthPulse AI Facebook publish failed: {fb.get('error')}")
        return {"success": False, "error": fb.get("error")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WealthPulse AI Automated Reels Publisher")
    parser.add_argument("--pillar", default="auto", choices=["auto", "ai_tools", "money_habits", "investing", "side_hustle", "mindset"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    res = run_wealth_cycle(pillar=args.pillar, dry_run=args.dry_run, force=args.force)
    if not res.get("success"):
        raise SystemExit(1)
