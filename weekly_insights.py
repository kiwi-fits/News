"""
Weekly Insights & Self-Optimizing Video Strategy Engine.

Runs every Sunday (via GitHub Actions or CLI) across all 3 channels:
  1. WealthPulse AI (YouTube Shorts + Facebook Reels)
  2. Jesus Hears You (YouTube Shorts + Facebook Reels + 1:1 Thought Photos)
  3. Tamil News (YouTube Shorts + Facebook Reels)

Fetches 7-day views, likes, and comments, asks Gemini to synthesize what worked best,
saves `weekly_strategy.json` (read automatically by the daily video pipelines),
and writes a human-readable `weekly_insights_report.md`.
"""

import datetime
import json
import os
import time
import requests

from config import (
    BASE_DIR,
    GEMINI_API_KEY,
    FB_PAGE_ID,
    FB_ACCESS_TOKEN,
    CHRISTIAN_FB_PAGE_ID,
    CHRISTIAN_FB_ACCESS_TOKEN,
    WEALTH_FB_PAGE_ID,
    WEALTH_FB_ACCESS_TOKEN,
    YOUTUBE_CLIENT_ID,
    YOUTUBE_CLIENT_SECRET,
    YOUTUBE_REFRESH_TOKEN,
    NEWS_YOUTUBE_CLIENT_ID,
    NEWS_YOUTUBE_CLIENT_SECRET,
    NEWS_YOUTUBE_REFRESH_TOKEN,
    WEALTH_YOUTUBE_CLIENT_ID,
    WEALTH_YOUTUBE_CLIENT_SECRET,
    WEALTH_YOUTUBE_REFRESH_TOKEN,
    redact_url_secrets,
)

WEEKLY_STRATEGY_FILE = os.path.join(BASE_DIR, "weekly_strategy.json")
WEEKLY_REPORT_FILE = os.path.join(BASE_DIR, "weekly_insights_report.md")


def _load_json(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path: str, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _refresh_yt_token(client_id: str, client_secret: str, refresh_token: str) -> str | None:
    if not (client_id and client_secret and refresh_token):
        return None
    try:
        r = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=12,
        )
        if r.status_code == 200:
            return r.json().get("access_token")
    except Exception:
        pass
    return None


def _fetch_yt_stats(video_ids: list[str], access_token: str | None) -> dict[str, dict]:
    if not (video_ids and access_token):
        return {}
    out = {}
    clean_ids = [str(v).strip() for v in video_ids if v][:45]
    try:
        r = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "statistics", "id": ",".join(clean_ids)},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if r.status_code == 200:
            for item in r.json().get("items", []):
                st = item.get("statistics", {})
                out[item["id"]] = {
                    "views": int(st.get("viewCount", 0) or 0),
                    "likes": int(st.get("likeCount", 0) or 0),
                    "comments": int(st.get("commentCount", 0) or 0),
                }
    except Exception:
        pass
    return out


def _fetch_fb_post_stats(video_id: str, access_token: str, own_page_id: str = "") -> tuple[int, int, int]:
    """Fetches FB Reels plays/views, likes, and real viewer comments (excluding our own Page's comments)."""
    if not (video_id and access_token):
        return 0, 0, 0
    views, likes, viewer_comments = 0, 0, 0
    try:
        r = requests.get(
            f"https://graph.facebook.com/v21.0/{video_id}",
            params={"fields": "views,likes.summary(true),comments.limit(25){from}", "access_token": access_token},
            timeout=8,
        )
        if r.status_code == 200:
            d = r.json()
            views = int(d.get("views", 0) or 0)
            likes = int(((d.get("likes") or {}).get("summary") or {}).get("total_count", 0) or 0)
            raw_comments = (d.get("comments") or {}).get("data") or []
            own_id = str(own_page_id or "").strip()
            viewer_comments = sum(
                1 for c in raw_comments
                if not own_id or str(((c.get("from") or {}).get("id") or "")).strip() != own_id
            )
    except Exception:
        pass
    if views == 0:
        try:
            ri = requests.get(
                f"https://graph.facebook.com/v21.0/{video_id}/video_insights",
                params={"metric": "blue_reels_play_count,fb_reels_total_plays,total_video_views", "access_token": access_token},
                timeout=8,
            )
            if ri.status_code == 200:
                for item in (ri.json().get("data") or []):
                    vals = item.get("values") or []
                    if vals:
                        v = vals[0].get("value", 0)
                        if isinstance(v, (int, float)) and int(v) > views:
                            views = int(v)
        except Exception:
            pass
    return views, likes, viewer_comments


def _is_within_days(ts_str: str, days: int = 7) -> bool:
    if not ts_str:
        return True
    try:
        dt = datetime.datetime.strptime(str(ts_str)[:19], "%Y-%m-%d %H:%M:%S")
        return (datetime.datetime.now() - dt).days <= days
    except Exception:
        return True


def collect_channel_metrics(
    name: str,
    history_file: str,
    fb_token: str,
    yt_creds: tuple[str, str, str],
    category_key: str = "pillar",
    fb_page_id: str = "",
    has_yt_seed_comment: bool = False,
) -> dict:
    hist = _load_json(os.path.join(BASE_DIR, history_file), [])
    recent = [h for h in hist if isinstance(h, dict) and _is_within_days(h.get("timestamp", ""), 7)][:25]
    if not recent:
        recent = [h for h in hist if isinstance(h, dict)][:15]

    yt_ids = [h.get("youtube_video_id") for h in recent if h.get("youtube_video_id")]
    yt_token = _refresh_yt_token(*yt_creds)
    yt_map = _fetch_yt_stats(yt_ids, yt_token)

    posts = []
    cat_scores: dict[str, list[int]] = {}
    for h in recent:
        views, likes, comments = 0, 0, 0
        yt_id = h.get("youtube_video_id")
        fb_id = h.get("fb_video_id") or h.get("photo_id")
        if yt_id and yt_id in yt_map:
            views += yt_map[yt_id]["views"]
            likes += yt_map[yt_id]["likes"]
            yt_c = yt_map[yt_id]["comments"]
            comments += max(0, yt_c - 1) if has_yt_seed_comment else yt_c
        if fb_id and fb_token:
            fv, fl, fc = _fetch_fb_post_stats(str(fb_id), fb_token, own_page_id=fb_page_id)
            views += fv
            likes += fl
            comments += fc

        score = views + likes * 10 + comments * 20
        cat = str(h.get(category_key) or h.get("category") or "general").lower()
        title = str(h.get("headline") or h.get("title") or h.get("thought") or "")[:90]
        posts.append({
            "title": title,
            "category": cat,
            "views": views,
            "likes": likes,
            "comments": comments,
            "score": score,
            "timestamp": h.get("timestamp", ""),
        })
        cat_scores.setdefault(cat, []).append(score)

    posts.sort(key=lambda x: x["score"], reverse=True)
    avg_by_cat = {c: round(sum(v) / len(v), 1) for c, v in cat_scores.items() if v}
    top_cats = [c for c, _ in sorted(avg_by_cat.items(), key=lambda kv: kv[1], reverse=True)]
    return {
        "channel": name,
        "posts_analyzed": len(posts),
        "total_views": sum(p["views"] for p in posts),
        "total_likes": sum(p["likes"] for p in posts),
        "total_comments": sum(p["comments"] for p in posts),
        "avg_by_category": avg_by_cat,
        "top_categories": top_cats[:3],
        "top_posts": posts[:5],
        "bottom_posts": posts[-3:] if len(posts) >= 4 else [],
    }


def _synthesize_strategy_with_gemini(metrics: dict) -> dict:
    """Asks Gemini to convert raw 7-day metrics into actionable creative directives for next week."""
    fallback = {}
    for key, m in metrics.items():
        fallback[key] = {
            "top_pillars": m.get("top_categories", [])[:2],
            "winning_hook_formula": "Lead with a specific number, clear benefit, or curiosity gap in the first 3 seconds.",
            "avoid_angles": "Avoid generic, slow introductions without a concrete takeaway.",
            "content_directives": [
                "Open immediately with a bold, curiosity-driven statement.",
                "Keep sentences punchy and visual for high retention.",
            ],
            "top_hooks": [p["title"] for p in m.get("top_posts", [])[:3] if p.get("title")],
        }

    if not GEMINI_API_KEY:
        return fallback

    compact = {
        k: {
            "posts": v["posts_analyzed"],
            "views": v["total_views"],
            "likes": v["total_likes"],
            "comments": v["total_comments"],
            "avg_by_category": v["avg_by_category"],
            "top_posts": [{"title": p["title"], "cat": p["category"], "views": p["views"], "likes": p["likes"]} for p in v["top_posts"][:4]],
            "bottom_posts": [{"title": p["title"], "cat": p["category"], "views": p["views"]} for p in v["bottom_posts"][:2]],
        }
        for k, v in metrics.items()
    }
    prompt = (
        "You are a viral short-form video growth strategist analyzing the past 7 days of performance across 3 channels:\n"
        f"{json.dumps(compact, ensure_ascii=False)}\n\n"
        "Return ONLY valid JSON with keys \"wealth\", \"christian\", and \"news\".\n"
        "For EACH channel, return:\n"
        '- "top_pillars": array of top 1-2 category/pillar names to prioritize next week\n'
        '- "winning_hook_formula": 1-2 concise sentences describing the hook pattern that performed best\n'
        '- "avoid_angles": 1 concise sentence on what underperformed or to avoid\n'
        '- "content_directives": array of 2-3 short, actionable rules for next week\'s scripts\n'
        '- "top_hooks": array of up to 3 best-performing headlines from top_posts'
    )
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
            r = requests.post(
                url,
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
                timeout=30,
            )
            if r.status_code != 200:
                continue
            cands = r.json().get("candidates") or []
            parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
            raw = "".join(p.get("text", "") for p in parts).strip()
            if "```" in raw:
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            parsed = json.loads(raw.strip())
            if isinstance(parsed, dict) and "wealth" in parsed:
                return parsed
        except Exception as e:
            print(f"Notice: Gemini weekly strategy notice ({model_name}): {redact_url_secrets(e)}")
    return fallback


def write_markdown_report(metrics: dict, strategy: dict):
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M IST")
    lines = [
        f"# Weekly Channel Insights & Auto-Strategy Report",
        f"_Generated: {now_str}_",
        "",
    ]
    for key, label in (("wealth", "WealthPulse AI"), ("christian", "Jesus Hears You"), ("news", "Tamil News")):
        m = metrics.get(key, {})
        s = strategy.get(key, {})
        lines.extend([
            f"## {label}",
            f"- **Posts Analyzed (7d)**: {m.get('posts_analyzed', 0)} | **Views**: {m.get('total_views', 0):,} | **Likes**: {m.get('total_likes', 0):,} | **Comments**: {m.get('total_comments', 0):,}",
            f"- **Priority Pillars / Categories**: `{', '.join(s.get('top_pillars') or m.get('top_categories') or ['auto'])}`",
            f"- **Winning Hook Formula**: {s.get('winning_hook_formula', 'N/A')}",
            f"- **Avoid Next Week**: {s.get('avoid_angles', 'N/A')}",
            "- **Top Performing Posts**:",
        ])
        for p in m.get("top_posts", [])[:3]:
            lines.append(f"  - {p['title']} *(Views: {p['views']:,}, Likes: {p['likes']}, Comments: {p['comments']})*")
        lines.append("")

    with open(WEEKLY_REPORT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")


def run_weekly_insights() -> dict:
    print("📊 Running Weekly Insights & Auto-Strategy Engine...")
    metrics = {
        "wealth": collect_channel_metrics(
            "WealthPulse AI",
            "wealth_history.json",
            WEALTH_FB_ACCESS_TOKEN,
            (WEALTH_YOUTUBE_CLIENT_ID, WEALTH_YOUTUBE_CLIENT_SECRET, WEALTH_YOUTUBE_REFRESH_TOKEN),
            category_key="pillar",
            fb_page_id=WEALTH_FB_PAGE_ID,
            has_yt_seed_comment=False,
        ),
        "christian": collect_channel_metrics(
            "Jesus Hears You",
            "christian_history.json",
            CHRISTIAN_FB_ACCESS_TOKEN,
            (YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN),
            category_key="category",
            fb_page_id=CHRISTIAN_FB_PAGE_ID,
            has_yt_seed_comment=True,
        ),
        "news": collect_channel_metrics(
            "Tamil News",
            "reels_history.json",
            FB_ACCESS_TOKEN,
            (NEWS_YOUTUBE_CLIENT_ID, NEWS_YOUTUBE_CLIENT_SECRET, NEWS_YOUTUBE_REFRESH_TOKEN),
            category_key="category",
            fb_page_id=FB_PAGE_ID,
            has_yt_seed_comment=True,
        ),
    }

    strategy = _synthesize_strategy_with_gemini(metrics)
    payload = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "metrics_summary": {
            k: {
                "posts_analyzed": v["posts_analyzed"],
                "total_views": v["total_views"],
                "total_likes": v["total_likes"],
                "total_comments": v["total_comments"],
            }
            for k, v in metrics.items()
        },
        **strategy,
    }
    _save_json(WEEKLY_STRATEGY_FILE, payload)
    write_markdown_report(metrics, strategy)
    print(f"✅ Saved weekly strategy -> {WEEKLY_STRATEGY_FILE}")
    print(f"✅ Saved weekly report   -> {WEEKLY_REPORT_FILE}")
    return payload


if __name__ == "__main__":
    run_weekly_insights()
