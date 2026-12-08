#!/usr/bin/env python3
import os
import sys
import time
import argparse
from pipeline import run_automated_news_cycle, run_automated_evergreen_cycle
from scheduler import scheduler
from config import OUTPUT_DIR

def cleanup_generated_media():
    """Removes all temporary audio, image, and video files from OUTPUT_DIR."""
    if os.path.exists(OUTPUT_DIR):
        for f in os.listdir(OUTPUT_DIR):
            if f.endswith(('.mp4', '.jpg', '.jpeg', '.mp3', '.png', '.webm')):
                try:
                    os.remove(os.path.join(OUTPUT_DIR, f))
                except Exception:
                    pass

def main():
    parser = argparse.ArgumentParser(description="AI Tamil News Reels Automation CLI")
    parser.add_argument("--once", action="store_true", help="Execute one newsroom cycle and exit")
    parser.add_argument("--dry-run", action="store_true", help="Generate reel without uploading to Facebook or YouTube")
    parser.add_argument("--force", action="store_true", help="Force cycle execution even if daily target is reached")
    parser.add_argument("--youtube", action="store_true", help="Publish news reel directly to YouTube Shorts alongside Facebook")
    parser.add_argument("--long-form", action="store_true", help="Force a 16:9 daily news roundup video now")
    args = parser.parse_args()

    # Pre-clean any stale files
    cleanup_generated_media()

    auto_publish = not args.dry_run
    publish_to_youtube = True if args.youtube else None
    print(f"🎬 Starting AI Tamil News Reels Runner (Auto-Publish: {auto_publish}, YouTube: {publish_to_youtube}, Force: {args.force})...")

    try:
        if args.long_form:
            from long_form_pipeline import run_daily_news_long_form_cycle
            lf_res = run_daily_news_long_form_cycle(auto_publish=auto_publish)
            print("16:9 News Long-Form Result:", lf_res)
            cleanup_generated_media()
            return 0 if lf_res.get("success") else 1

        result = run_automated_news_cycle(auto_publish=auto_publish, force=args.force, publish_to_youtube=publish_to_youtube)
        print("Cycle Execution Result:", result)
        if result.get("processed"):
            print("🎉 Successfully processed and published a new Reel story!")
        else:
            print(f"ℹ️ {result.get('message', 'No new unseen stories.')}")
            now = time.time()
            mins_idle = (now - scheduler.last_post_timestamp) / 60
            if mins_idle >= 30 and (args.force or result.get("message", "").find("Daily target") == -1):
                print(f"⏰ News quiet for {int(mins_idle)}m. Triggering Evergreen Fallback...")
                ev_res = run_automated_evergreen_cycle(auto_publish=auto_publish, force=args.force, publish_to_youtube=publish_to_youtube)
                if ev_res.get("processed"):
                    print("🎉 Successfully published Evergreen Fallback Reel!")

        # Trigger daily 16:9 News Roundup once per day inside 09:15 AM - 04:45 PM IST
        from long_form_scheduler import should_post_long_form_now
        if should_post_long_form_now("news"):
            from long_form_pipeline import run_daily_news_long_form_cycle
            lf_res = run_daily_news_long_form_cycle(auto_publish=auto_publish)
            print("📺 Daily 16:9 News Roundup Result:", lf_res)

        # Post-clean any leftover media files
        cleanup_generated_media()
        return 0
    except Exception as e:
        print(f"❌ Error during automation cycle: {e}")
        cleanup_generated_media()
        return 1

if __name__ == "__main__":
    sys.exit(main())
