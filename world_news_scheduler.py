import datetime
import threading
import time
from config import WORLD_POST_INTERVAL_MINUTES
from world_news_pipeline import run_automated_world_news_cycle


class WorldNewsScheduler:
    def __init__(self):
        self.running = False
        self.is_processing = False
        self.last_run_time = None
        self.last_post_timestamp = 0.0
        self.logs = []
        self._thread = None
        self._stop_event = threading.Event()
        self._lock = threading.RLock()

    def log(self, message):
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        entry = f"[{now_str}] {message}"
        print(f"🌍 World News Scheduler: {entry}")
        with self._lock:
            self.logs.insert(0, entry)
            self.logs = self.logs[:30]

    def get_status(self):
        interval_sec = max(5, WORLD_POST_INTERVAL_MINUTES) * 60
        now = time.time()
        if self.last_post_timestamp > 0:
            remaining = max(0, int((self.last_post_timestamp + interval_sec) - now))
        else:
            remaining = interval_sec if self.running else 0
        return {
            "running": self.running,
            "is_processing": self.is_processing,
            "interval_minutes": WORLD_POST_INTERVAL_MINUTES,
            "last_run_time": self.last_run_time,
            "remaining_seconds": remaining,
            "logs": self.logs[:15]
        }

    def start(self):
        with self._lock:
            if self.running:
                return
            self.running = True
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            self.log(f"Started World News autonomous scheduler (every {WORLD_POST_INTERVAL_MINUTES}m).")

    def stop(self):
        with self._lock:
            self.running = False
            self._stop_event.set()
            self.log("Stopped World News scheduler.")

    def trigger_now(self):
        if self.is_processing:
            return {"success": False, "message": "World News pipeline is already processing."}
        threading.Thread(target=self._execute_cycle, args=(True,), daemon=True).start()
        return {"success": True, "message": "Triggered World News cycle in background."}

    def _execute_cycle(self, force=False):
        self.is_processing = True
        try:
            self.log("Scanning global English feeds for breaking news...")
            res = run_automated_world_news_cycle(auto_publish=True, force=force)
            self.last_run_time = datetime.datetime.now().strftime("%H:%M:%S")
            if res.get("processed"):
                self.last_post_timestamp = time.time()
                headline = (res.get("reel") or {}).get("headline", "World Story")
                self.log(f"Published World News Reel: {headline[:55]}")
            else:
                self.log(res.get("message") or res.get("error") or "No new stories.")
        except Exception as e:
            self.log(f"Cycle error: {e}")
        finally:
            self.is_processing = False

    def _loop(self):
        interval_sec = max(5, WORLD_POST_INTERVAL_MINUTES) * 60
        while self.running and not self._stop_event.is_set():
            now = time.time()
            if not self.is_processing and (now - self.last_post_timestamp) >= interval_sec:
                self._execute_cycle(force=False)
            self._stop_event.wait(15)


world_scheduler = WorldNewsScheduler()
