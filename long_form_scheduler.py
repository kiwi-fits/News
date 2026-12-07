"""Daily 16:9 long-form video scheduler (posts once daily between 09:15 AM and 04:45 PM)."""

from datetime import datetime, time as dtime
import json
import os
import random
from config import BASE_DIR

STATE_FILE = os.path.join(BASE_DIR, "long_form_state.json")
WINDOW_START = dtime(9, 15)
WINDOW_END = dtime(16, 45)


def _load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def get_today_target_time(state: dict) -> dtime:
    """Return today's scheduled post time between 09:15 and 16:45 (cached per day)."""
    today = datetime.now().strftime("%Y-%m-%d")
    if state.get("target_date") == today and state.get("target_time"):
        hh, mm = map(int, state["target_time"].split(":"))
        return dtime(hh, mm)

    start_mins = WINDOW_START.hour * 60 + WINDOW_START.minute
    end_mins = WINDOW_END.hour * 60 + WINDOW_END.minute
    chosen = random.randint(start_mins, end_mins)
    hh, mm = divmod(chosen, 60)
    state["target_date"] = today
    state["target_time"] = f"{hh:02d}:{mm:02d}"
    _save_state(state)
    return dtime(hh, mm)


def should_post_long_form_now() -> bool:
    """True once per day when current local time is within 09:15–16:45 and past today's target."""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    state = _load_state()
    if state.get("last_posted_date") == today:
        return False

    cur_t = now.time()
    if not (WINDOW_START <= cur_t <= WINDOW_END):
        return False

    target_t = get_today_target_time(state)
    return cur_t >= target_t


def mark_long_form_posted(video_path: str) -> None:
    state = _load_state()
    state["last_posted_date"] = datetime.now().strftime("%Y-%m-%d")
    state["last_video"] = video_path
    _save_state(state)
