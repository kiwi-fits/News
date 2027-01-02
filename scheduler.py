import datetime
import json
import os
import threading
import time

from config import AUTO_POST_INTERVAL_MINUTES, AUTO_POST_INTERVAL_SECONDS, FB_ACCESS_TOKEN, FB_PAGE_ID
from long_form_pipeline import run_daily_news_long_form_cycle
from long_form_scheduler import should_post_long_form_now
from news_bulletin_pipeline import run_tamil_news_bulletin


class AutoReelScheduler:
    """Runs the 2-Hour Tamil Breaking News Bulletin (Hyperframes) for local Studio mode."""

    def __init__(self):
        self.running = False
        self.interval_seconds = max(60, AUTO_POST_INTERVAL_SECONDS if AUTO_POST_INTERVAL_SECONDS > 0 else (AUTO_POST_INTERVAL_MINUTES * 60))
        self.interval_minutes = round(self.interval_seconds / 60.0, 2)
        self.auto_publish_fb = bool(FB_PAGE_ID and FB_ACCESS_TOKEN)
        self.last_run_time = None
        self.next_run_time = None
        self.next_run_timestamp = None
        self.last_post_timestamp = time.time()
        self.is_processing = False
        self.logs = []
        self._thread = None
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._init_last_post_time()
        self.reset_countdown()

    def _init_last_post_time(self):
        try:
            h_file = os.path.join(os.path.dirname(__file__), "reels_history.json")
            if os.path.exists(h_file):
                with open(h_file, "r", encoding="utf-8") as f:
                    history = json.load(f)
                if isinstance(history, list):
                    for item in history:
                        if (item.get("status") or "").startswith("Published") or item.get("fb_video_id") or item.get("youtube_video_id"):
                            ts_str = item.get("timestamp")
                            if ts_str:
                                ts_val = datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").timestamp()
                                if ts_val > self.last_post_timestamp:
                                    self.last_post_timestamp = ts_val
        except Exception:
            pass

    def log(self, message):
        entry = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {message}"
        print(f"⏰ Scheduler: {entry}")
        with self._lock:
            self.logs.insert(0, entry)
            self.logs = self.logs[:30]

    def reset_countdown(self):
        with self._lock:
            self.next_run_timestamp = time.time() + self.interval_seconds
            next_dt = datetime.datetime.now() + datetime.timedelta(seconds=self.interval_seconds)
            self.next_run_time = next_dt.strftime("%Y-%m-%d %H:%M:%S")

    def record_post_event(self, headline=""):
        with self._lock:
            self.last_post_timestamp = time.time()
            self.reset_countdown()
            if headline:
                self.log(f"Bulletin posted: '{headline[:35]}...' | Resetting countdown.")

    def start(self):
        with self._lock:
            if self.running:
                return False
            self.running = True
            self._stop_event.clear()
            self.reset_countdown()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="AutoReelScheduler")
            self._thread.start()
        self.log("2-Hour Hyperframes Bulletin scheduler started.")
        return True

    def stop(self):
        with self._lock:
            if not self.running:
                return False
            self.running = False
            self._stop_event.set()
            self.next_run_time = None
            self.next_run_timestamp = None
            self.is_processing = False
        self.log("Scheduler stopped.")
        return True

    def set_interval(self, minutes):
        with self._lock:
            self.interval_seconds = max(60, int(float(minutes) * 60))
            self.interval_minutes = round(self.interval_seconds / 60.0, 2)
            self.reset_countdown()
            self.log(f"Interval updated to {self.interval_minutes}m.")

    def run_cycle_now(self):
        def worker():
            with self._lock:
                if self.is_processing:
                    self.log("Bulletin cycle already running...")
                    return
                self.is_processing = True
            try:
                res = run_tamil_news_bulletin(max_stories=3, dry_run=not self.auto_publish_fb)
                if res.get("success") and not res.get("skipped"):
                    self.record_post_event("Tamil News Bulletin")
            except Exception as e:
                self.log(f"Bulletin execution error: {e}")
            finally:
                with self._lock:
                    self.is_processing = False
                    self.last_run_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _loop(self):
        self.reset_countdown()
        self._stop_event.wait(3)
        while self.running and not self._stop_event.is_set():
            self._stop_event.wait(30)
            if self._stop_event.is_set() or not self.running:
                break
            if self.is_processing:
                continue

            if should_post_long_form_now("news"):
                with self._lock:
                    self.is_processing = True
                try:
                    run_daily_news_long_form_cycle(auto_publish=self.auto_publish_fb)
                except Exception as e:
                    self.log(f"16:9 News Roundup error: {e}")
                finally:
                    with self._lock:
                        self.is_processing = False

            if self.next_run_timestamp and time.time() < self.next_run_timestamp:
                continue

            with self._lock:
                self.is_processing = True
            try:
                res = run_tamil_news_bulletin(max_stories=3, dry_run=not self.auto_publish_fb)
                if res.get("success") and not res.get("skipped"):
                    self.record_post_event("Tamil News Bulletin")
                else:
                    self.reset_countdown()
            except Exception as e:
                self.log(f"Bulletin cycle error: {e}")
                self.reset_countdown()
            finally:
                with self._lock:
                    self.is_processing = False
                    self.last_run_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def get_status(self):
        with self._lock:
            now = time.time()
            rem = 0 if self.is_processing else max(0, int((self.next_run_timestamp or now) - now))
            since = int(max(0, now - self.last_post_timestamp))
            return {
                "running": self.running,
                "interval_seconds": self.interval_seconds,
                "interval_minutes": self.interval_minutes,
                "auto_publish_fb": self.auto_publish_fb,
                "last_run": self.last_run_time or "Never",
                "next_run": self.next_run_time or ("Pending" if self.running else "Stopped"),
                "next_run_timestamp": self.next_run_timestamp,
                "seconds_remaining": rem,
                "last_post_timestamp": self.last_post_timestamp,
                "secs_since_last_post": since,
                "mins_since_last_post": int(since / 60),
                "is_processing": self.is_processing,
                "logs": list(self.logs),
            }


scheduler = AutoReelScheduler()
