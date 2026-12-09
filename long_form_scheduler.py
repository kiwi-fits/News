"""Daily 16:9 long-form video scheduler (posts once daily per channel between 09:15 AM and 04:45 PM)."""

from datetime import datetime, time as dtime, timedelta, timezone
import json
import os
import random
from config import BASE_DIR

IST = timezone(timedelta(hours=5, minutes=30))
STATE_FILE = os.path.join(BASE_DIR, "long_form_state.json")
WINDOW_START = dtime(9, 15)
WINDOW_END = dtime(16, 45)


def _now_ist() -> datetime:
    return datetime.now(IST)


def load_long_form_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def save_long_form_state(state: dict) -> None:
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, separators=(",", ":"))
    except Exception as e:
        print(f"Notice: Failed to save long-form state: {e}")


def get_today_target_time(channel: str = "christian") -> dtime:
    """Return today's scheduled post time between 09:15 and 16:45 (cached per day & channel)."""
    state = load_long_form_state()
    ch = state.setdefault(channel, {})
    today = _now_ist().strftime("%Y-%m-%d")
    if ch.get("target_date") == today and ch.get("target_time"):
        hh, mm = map(int, ch["target_time"].split(":"))
        return dtime(hh, mm)

    start_mins = WINDOW_START.hour * 60 + WINDOW_START.minute
    end_mins = WINDOW_END.hour * 60 + WINDOW_END.minute
    chosen = random.randint(start_mins, end_mins)
    hh, mm = divmod(chosen, 60)
    ch["target_date"] = today
    ch["target_time"] = f"{hh:02d}:{mm:02d}"
    save_long_form_state(state)
    return dtime(hh, mm)


def should_post_long_form_now(channel: str = "christian") -> bool:
    """True once per day per channel when local time is within 09:15–16:45 and past today's target."""
    now = _now_ist()
    today = now.strftime("%Y-%m-%d")
    state = load_long_form_state()
    ch = state.get(channel, {})
    if ch.get("last_posted_date") == today:
        return False

    cur_t = now.time()
    if not (WINDOW_START <= cur_t <= WINDOW_END):
        return False

    target_t = get_today_target_time(channel)
    return cur_t >= target_t


def mark_long_form_posted(
    video_path: str,
    channel: str = "christian",
    used_ids: list | None = None,
    fb_url: str | None = None,
    yt_url: str | None = None,
) -> None:
    state = load_long_form_state()
    ch = state.setdefault(channel, {})
    ch["last_posted_date"] = _now_ist().strftime("%Y-%m-%d")
    ch["last_video"] = os.path.basename(video_path) if video_path else ""
    if fb_url:
        ch["last_fb_url"] = fb_url
    if yt_url:
        ch["last_yt_url"] = yt_url
    if used_ids:
        existing = ch.get("used_recap_ids", [])
        existing.extend(str(x) for x in used_ids if str(x) not in existing)
        ch["used_recap_ids"] = existing[-200:]
    save_long_form_state(state)


def get_latest_long_form_url(channel: str = "christian", platform: str = "youtube") -> str | None:
    """Return the latest posted 16:9 video URL for cross-promotion in Shorts/Reels comments."""
    ch = load_long_form_state().get(channel, {})
    key = "last_yt_url" if platform == "youtube" else "last_fb_url"
    url = (ch.get(key) or "").strip()
    return url or None
