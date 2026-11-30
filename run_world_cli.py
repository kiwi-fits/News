#!/usr/bin/env python3
import os
import argparse
from world_news_pipeline import run_automated_world_news_cycle
from config import OUTPUT_DIR


def cleanup_world_media():
    if os.path.exists(OUTPUT_DIR):
        for f in os.listdir(OUTPUT_DIR):
            if f.startswith("world_") and f.endswith((".mp4", ".jpg", ".jpeg", ".mp3", ".png")):
                try:
                    os.remove(os.path.join(OUTPUT_DIR, f))
                except Exception:
                    pass


def main():
    parser = argparse.ArgumentParser(description="World News English AI Reels CLI")
    parser.add_argument("--once", action="store_true", help="Run one World News cycle and exit")
    parser.add_argument("--dry-run", action="store_true", help="Render reel without publishing to Facebook")
    parser.add_argument("--force", action="store_true", help="Ignore daily limit")
    args = parser.parse_args()

    auto_publish = not args.dry_run
    print(f"🌍 Starting World News Runner (Auto-Publish: {auto_publish}, Force: {args.force})...")
    res = run_automated_world_news_cycle(auto_publish=auto_publish, force=args.force)
    print("Result:", res)


if __name__ == "__main__":
    main()
