import os
import json
import time
import datetime
import threading
import subprocess

MAC_HEARTBEAT_FILE = os.path.join(os.path.dirname(__file__), "mac_heartbeat.json")
_heartbeat_thread = None
_stop_heartbeat = threading.Event()
_last_hb_push_ts = 0.0

# Every state file the local Mac writes.
STATE_FILES = [
    "mac_heartbeat.json",
    "seen_articles.json",
    "reels_history.json",
    "evergreen_state.json",
    "rejected_articles.json",
    "news_seen_topics.json",
    "fb_block_state.json",
    "replied_comments.json",
    "christian_history.json",
    "christian_state.json",
    "christian_seen_verses.json",
    "pixabay_seen.json",
    "long_form_state.json",
    "analytics_state.json",
    "pending_uploads.json",
    "youtube_quota_state.json",
]


def _git(*args, timeout=18):
    return subprocess.run(["git", *args], timeout=timeout, capture_output=True, text=True)


def record_heartbeat(status="online", push_to_git=False):
    """
    Records local Mac heartbeat status and timestamp.
    If push_to_git is True, commits and pushes to GitHub only when real state files
    changed or >= 420s elapsed since the last pushed heartbeat.
    """
    now_utc = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    hb = {
        "status": status,
        "last_heartbeat": now_utc if status == "online" else 0,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "local_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
    try:
        with open(MAC_HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            json.dump(hb, f, indent=2)
    except Exception as e:
        print(f"Notice: Failed to write heartbeat: {e}")

    if push_to_git:
        sync_heartbeat_to_git()


def sync_heartbeat_to_git(is_offline_handover=False):
    """Commits and pushes state files to GitHub, avoiding empty timestamp-only commit churn."""
    global _last_hb_push_ts
    try:
        non_hb = [f for f in STATE_FILES if f != "mac_heartbeat.json" and os.path.exists(f)]
        has_state_changes = bool(non_hb and _git("status", "--porcelain", *non_hb, timeout=6).stdout.strip())
        now = time.time()
        if not is_offline_handover and not has_state_changes and (now - _last_hb_push_ts) < 420:
            return

        existing = [f for f in STATE_FILES if os.path.exists(f)]
        _git("add", *existing, timeout=10)
        if _git("diff", "--staged", "--quiet", timeout=6).returncode != 0:
            commit_msg = "Handover: Local Mac offline - Cloud Runner start" if is_offline_handover else "Sync Mac state & heartbeat [skip ci]"
            _git("commit", "-m", commit_msg, timeout=10)

        if _git("push", "origin", "main", "--quiet").returncode == 0:
            _last_hb_push_ts = now
            return

        pull = _git("pull", "--rebase", "--autostash", "-X", "ours", "origin", "main", "--quiet", timeout=60)
        if pull.returncode != 0:
            _git("rebase", "--abort", timeout=10)
            print(f"Notice: Heartbeat git rebase failed: {(pull.stderr or '').strip()[:300]}")
            return
        push = _git("push", "origin", "main", "--quiet")
        if push.returncode == 0:
            _last_hb_push_ts = now
        else:
            print(f"Notice: Heartbeat git push failed: {(push.stderr or '').strip()[:300]}")
    except Exception as e:
        print(f"Notice: Git sync heartbeat error: {e}")


def mark_offline_and_sync():
    """Called on stop to immediately yield control to cloud."""
    print("📡 Handing control over to Cloud Runner...")
    record_heartbeat(status="offline", push_to_git=False)
    sync_heartbeat_to_git(is_offline_handover=True)


def start_heartbeat_loop(interval_seconds=480):
    """Starts a daemon thread that refreshes heartbeat every 8m (within 10m cloud window)."""
    global _heartbeat_thread
    if _heartbeat_thread and _heartbeat_thread.is_alive():
        return

    _stop_heartbeat.clear()

    def _loop():
        record_heartbeat(status="online", push_to_git=True)
        while not _stop_heartbeat.is_set():
            _stop_heartbeat.wait(interval_seconds)
            if not _stop_heartbeat.is_set():
                record_heartbeat(status="online", push_to_git=True)

    _heartbeat_thread = threading.Thread(target=_loop, daemon=True, name="MacHeartbeatThread")
    _heartbeat_thread.start()


def stop_heartbeat_loop():
    _stop_heartbeat.set()
    mark_offline_and_sync()
