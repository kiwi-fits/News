import os
import json
import datetime
import threading
import subprocess

MAC_HEARTBEAT_FILE = os.path.join(os.path.dirname(__file__), "mac_heartbeat.json")
_heartbeat_thread = None
_stop_heartbeat = threading.Event()

# Every state file the local Mac writes. All of them must be committed before
# `git pull --rebase`, otherwise git refuses to rebase with a dirty tree, the push
# is rejected, and the cloud runner never sees a fresh heartbeat (=> double posting).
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
]


def _git(*args, timeout=18):
    return subprocess.run(["git", *args], timeout=timeout, capture_output=True, text=True)


def record_heartbeat(status="online", push_to_git=False):
    """
    Records local Mac heartbeat status and timestamp.
    If push_to_git is True, commits and pushes to GitHub so Cloud runner knows Mac state.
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
    """Commits and pushes mac_heartbeat.json and all dedup state to GitHub."""
    try:
        existing = [f for f in STATE_FILES if os.path.exists(f)]
        _git("add", *existing, timeout=10)
        if _git("diff", "--staged", "--quiet", timeout=6).returncode != 0:
            commit_msg = "Handover: Local Mac offline - Cloud Runner start" if is_offline_handover else "Sync Mac heartbeat [skip ci]"
            _git("commit", "-m", commit_msg, timeout=10)

        if _git("push", "origin", "main", "--quiet").returncode == 0:
            return

        # Remote moved ahead (cloud runner committed). Rebase, auto-stashing any
        # uncommitted code edits so the rebase is never refused.
        pull = _git("pull", "--rebase", "--autostash", "-X", "ours", "origin", "main", "--quiet", timeout=60)
        if pull.returncode != 0:
            # Never leave the repo stuck mid-rebase; that would block every future sync.
            _git("rebase", "--abort", timeout=10)
            print(f"Notice: Heartbeat git rebase failed: {(pull.stderr or '').strip()[:300]}")
            return
        push = _git("push", "origin", "main", "--quiet")
        if push.returncode != 0:
            print(f"Notice: Heartbeat git push failed: {(push.stderr or '').strip()[:300]}")
    except Exception as e:
        print(f"Notice: Git sync heartbeat error: {e}")


def mark_offline_and_sync():
    """Called on stop to immediately yield control to cloud."""
    print("📡 Handing control over to Cloud Runner...")
    record_heartbeat(status="offline", push_to_git=False)
    sync_heartbeat_to_git(is_offline_handover=True)


def start_heartbeat_loop(interval_seconds=240):
    """Starts a daemon thread that periodically refreshes heartbeat while local server runs."""
    global _heartbeat_thread
    if _heartbeat_thread and _heartbeat_thread.is_alive():
        return

    _stop_heartbeat.clear()

    def _loop():
        # First heartbeat immediately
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
