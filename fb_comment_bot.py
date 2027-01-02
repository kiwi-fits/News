import os
import json
import time
import re
import requests
from config import (
    BASE_DIR,
    GEMINI_API_KEY,
    CHRISTIAN_FB_PAGE_ID,
    CHRISTIAN_FB_ACCESS_TOKEN,
    FB_PAGE_ID,
    FB_ACCESS_TOKEN,
    WEALTH_FB_PAGE_ID,
    WEALTH_FB_ACCESS_TOKEN,
    CHRISTIAN_HISTORY_FILE,
    redact_url_secrets
)

REPLIED_COMMENTS_FILE = os.path.join(BASE_DIR, "replied_comments.json")

_session = requests.Session()
_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*"
})

def load_replied_comments():
    """
    Loads registry of all comments already answered by the AI bot.
    Never replies twice to the same comment.
    """
    if os.path.exists(REPLIED_COMMENTS_FILE):
        try:
            with open(REPLIED_COMMENTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            print(f"Notice: Failed to load replied comments: {e}")
    return {"replied_comment_ids": [], "replies": []}

def save_replied_comments(data):
    """
    Persists registry of answered comments to disk.
    """
    try:
        with open(REPLIED_COMMENTS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"Notice: Failed to save replied comments: {e}")

def record_replied_comment(comment_id, original_text, reply_text, commenter_name=None, post_id=None, reply_type="public", commenter_id=None):
    """
    Logs an answered comment to prevent duplicate responses (by comment ID AND by person+post).
    """
    data = load_replied_comments()
    cid_str = str(comment_id).strip()
    if cid_str not in data.get("replied_comment_ids", []):
        data.setdefault("replied_comment_ids", []).append(cid_str)

    # Track 1-reply-per-person-per-post key
    person_key = _build_person_post_key(post_id, commenter_id, commenter_name)
    if person_key and person_key not in data.get("replied_post_users", []):
        data.setdefault("replied_post_users", []).append(person_key)

    data.setdefault("replies", []).insert(0, {
        "comment_id": cid_str,
        "post_id": str(post_id or ""),
        "commenter_id": str(commenter_id or ""),
        "commenter_name": commenter_name or "Viewer",
        "comment_text": original_text,
        "reply_text": reply_text,
        "reply_type": reply_type,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
    })

    if len(data["replied_comment_ids"]) > 1000:
        data["replied_comment_ids"] = data["replied_comment_ids"][-1000:]
    if len(data.get("replied_post_users", [])) > 1500:
        data["replied_post_users"] = data["replied_post_users"][-1500:]
    if len(data["replies"]) > 300:
        data["replies"] = data["replies"][:300]

    save_replied_comments(data)


def _build_person_post_key(post_id, commenter_id=None, commenter_name=None):
    pid = str(post_id or "").strip()
    if not pid:
        return ""
    who = str(commenter_id or "").strip() or str(commenter_name or "").strip().lower()
    if not who or who in ("viewer", "friend", "நண்பரே", "channel owner"):
        return ""
    return f"{pid}:{who}"


def has_replied_to_person_on_post(post_id, commenter_id=None, commenter_name=None):
    """Returns True if we already replied to this person on this post (enforces 1 reply per person)."""
    key = _build_person_post_key(post_id, commenter_id, commenter_name)
    if not key:
        return False
    data = load_replied_comments()
    if key in data.get("replied_post_users", []):
        return True
    # Also check recent replies list for backwards compatibility
    pid = str(post_id or "").strip()
    who_id = str(commenter_id or "").strip()
    who_name = str(commenter_name or "").strip().lower()
    for r in data.get("replies", []):
        if str(r.get("post_id", "")).strip() != pid:
            continue
        if who_id and str(r.get("commenter_id", "")).strip() == who_id:
            return True
        if who_name and str(r.get("commenter_name", "")).strip().lower() == who_name:
            return True
    return False


def is_comment_already_replied(comment_id):
    data = load_replied_comments()
    return str(comment_id).strip() in data.get("replied_comment_ids", [])

def _detect_latam_lang(text: str) -> str:
    """Detects Spanish or Portuguese devotional comments so replies match the viewer's language."""
    low = (text or "").lower()
    pt_hints = ("amém", "deus", "obrigad", "abençoe", "oração", "senhor", "bom dia", "boa noite", "irmã", "irmão")
    es_hints = ("amén", "dios", "bendiga", "gracias", "bendiciones", "jesús", "oración", "señor", "buenos", "buenas", "herman")
    if any(w in low for w in pt_hints) or any(ch in low for ch in ("ã", "õ", "ç")):
        return "pt"
    if any(w in low for w in es_hints) or any(ch in low for ch in ("ñ", "¡", "¿", "á", "í", "ú")):
        return "es"
    return "en"


def generate_pastoral_ai_reply(comment_text, commenter_name=None, reel_context=None):
    """
    Uses Google Gemini to craft a warm, compassionate Christian pastoral reply in
    English, Spanish (🇪🇸), or Portuguese (🇧🇷) matching the commenter's language.
    """
    if not comment_text or not comment_text.strip():
        return None

    clean_text = comment_text.strip()
    name_str = f" from {commenter_name}" if commenter_name else ""
    lang = _detect_latam_lang(clean_text)
    lang_label = {"es": "Spanish", "pt": "Portuguese"}.get(lang, "English")

    prompt = f"""
You are the warm, compassionate pastoral voice for the Christian Facebook page "Jesus Hears You".
A viewer{name_str} just left this comment on our devotional Reel or Bible post:
"{clean_text}"

Reel context: {reel_context or 'Daily scripture promise & Christian prayer'}

Write a personal, faith-filled, and comforting reply strictly in {lang_label}:
1. If they said "Amen" / "Amén" / "Amém", "Praise the Lord", or similar: Send a warm, joyful blessing for their home and day.
2. If they asked for prayer (sickness, family, sadness, loneliness, exams): Write a heartfelt, specific 2-sentence prayer in Jesus' name lifting up their need.
3. If they asked a question about God or scripture: Offer gentle, encouraging Biblical reassurance.
4. Keep it short (25 to 45 words, 1-3 sentences).
5. Use warm faith emojis (🙏, ✨, 🕊️, 💖).
6. STRICT: NEVER say you are an AI or bot! Reply in {lang_label} only.

Return ONLY the reply text, no quotes, no extra formatting.
"""
    if GEMINI_API_KEY:
        models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-lite-latest"]
        for model in models:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.8, "maxOutputTokens": 120}
                }
                resp = _session.post(url, json=payload, headers={"x-goog-api-key": GEMINI_API_KEY}, timeout=12)
                if resp.status_code == 200:
                    data = resp.json()
                    ans = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                    ans = re.sub(r'^["\']|["\']$', '', ans).strip()
                    if ans:
                        return ans
            except Exception as e:
                print(f"Notice: Gemini comment reply notice ({model}): {e}")

    import random
    if lang == "es":
        return random.choice([
            "¡Amén! Que Dios bendiga ricamente tu hogar y llene tu vida de paz y milagros hoy en el nombre de Jesús! 🙏✨",
            "¡Dios te bendiga! Jesús escucha cada oración de tu corazón y camina contigo hoy. ¡Paz y victoria sobre tu familia! 🕊️💖",
        ])
    if lang == "pt":
        return random.choice([
            "Amém! Que Deus abençoe ricamente a sua casa e encha o seu dia de paz e milagres em nome de Jesus! 🙏✨",
            "Deus te abençoe! Jesus ouve cada oração do seu coração e cuida da sua família hoje. Paz e vitória! 🕊️💖",
        ])

    lower = clean_text.lower()
    if any(w in lower for w in ["amen", "praise", "hallelujah", "thank you", "thanks"]):
        return random.choice([
            "God bless you richly! May His divine peace, love, and favor fill your home and heart today! 🙏✨",
            "Amen and Amen! Stand firm on His promises today—the Lord is fighting your battles! 🕊️💖",
            "Blessings to you! May the grace of our Lord Jesus Christ surround your family with unshakeable peace! 🌟🙏"
        ])
    elif any(w in lower for w in ["pray", "sick", "heal", "help", "pain", "sad", "mother", "father", "son", "daughter"]):
        return "Lord Jesus, we lift this precious need to You. Touch them with Your divine healing and comfort, replace every worry with peace, and make a way where there seems to be no way. In Jesus' mighty name, Amen. We are praying with you! 🙏🕊️"
    else:
        return "Thank you for watching and sharing your heart with us! May the Lord bless you, protect your steps, and fill your day with His everlasting joy! ✝️🕊️"


def generate_wealth_ai_reply(comment_text, commenter_name=None, headline=None):
    """Uses Gemini to craft a sharp, helpful reply for WealthPulse AI viewers (no AI/bot mention)."""
    if not comment_text or not comment_text.strip():
        return None
    clean_text = comment_text.strip()
    name_str = f" from {commenter_name}" if commenter_name else ""
    prompt = f"""
You are the sharp, friendly host for the Personal Finance & AI Tools channel "WealthPulse AI".
A viewer{name_str} commented on our short video:
"{clean_text}"

Topic context: {headline or 'Actionable Personal Finance & AI Tools Playbooks'}

Write a concise, high-value reply in English (18 to 38 words):
1. Acknowledge their answer directly (e.g. if they commented YES/NO or shared an experience, respond specifically).
2. Share 1 tiny actionable tip or ask a quick follow-up question to keep the conversation going.
3. Encourage them to save the post & follow @WealthPulseAI for daily playbooks (educational only).
4. STRICT: NEVER say you are an AI or bot!

Return ONLY the reply text without surrounding quotes.
"""
    if GEMINI_API_KEY:
        for model in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-lite-latest"]:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                resp = _session.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.7, "maxOutputTokens": 110}},
                    headers={"x-goog-api-key": GEMINI_API_KEY},
                    timeout=12,
                )
                if resp.status_code == 200:
                    ans = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                    ans = re.sub(r'^["\']|["\']$', '', ans).strip()
                    if ans:
                        return ans
            except Exception as e:
                print(f"Notice: Gemini wealth reply notice ({model}): {e}")
    low = clean_text.lower()
    if "no" in low.split():
        return "Appreciate the honesty! Out of curiosity, what budgeting or AI system works best for you right now? Follow @WealthPulseAI for more daily playbooks!"
    return "Love that! Save this playbook so it stays handy when you set up your next workflow — and follow @WealthPulseAI for tomorrow's tip!"

def fetch_recent_christian_video_ids(max_videos=6):
    """
    Retrieves video IDs of recently posted devotional reels:
    1. Queries Facebook Graph API for active published reels directly from Page.
    2. Supplements with recent records from christian_history.json.
    """
    video_ids = []

    # 1. Live published reels directly from Facebook Graph API
    if CHRISTIAN_FB_PAGE_ID and CHRISTIAN_FB_ACCESS_TOKEN:
        try:
            url = f"https://graph.facebook.com/v19.0/{CHRISTIAN_FB_PAGE_ID}/videos?fields=id,title&limit={max_videos}&access_token={CHRISTIAN_FB_ACCESS_TOKEN}"
            resp = _session.get(url, timeout=12)
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                for v in data:
                    vid = str(v.get("id"))
                    if vid and vid not in video_ids:
                        video_ids.append(vid)
        except Exception as e:
            print(f"Notice: Failed to fetch videos from FB API: {e}")

    # 2. Supplement from local Reels history + 1:1 Daily Thought Photos
    if len(video_ids) < max_videos and os.path.exists(CHRISTIAN_HISTORY_FILE):
        try:
            with open(CHRISTIAN_HISTORY_FILE, "r", encoding="utf-8") as f:
                hist = json.load(f)
                if isinstance(hist, list):
                    for h in hist:
                        vid = h.get("fb_video_id")
                        if vid and str(vid) not in video_ids:
                            video_ids.append(str(vid))
        except Exception:
            pass

    thought_hist = os.path.join(BASE_DIR, "christian_thought_history.json")
    if os.path.exists(thought_hist):
        try:
            with open(thought_hist, "r", encoding="utf-8") as f:
                th = json.load(f)
            if isinstance(th, list):
                for item in th[:3]:
                    pid = item.get("photo_id")
                    if pid and str(pid) not in video_ids:
                        video_ids.append(str(pid))
        except Exception:
            pass

    return video_ids[:max_videos]

def fetch_comments_for_video(video_id, access_token):
    """
    Fetches top-level comments (plus existing replies) on a Facebook video/reel via Graph API.
    """
    url = f"https://graph.facebook.com/v19.0/{video_id}/comments"
    try:
        resp = _session.get(
            url,
            params={
                "fields": "id,message,from,created_time,comments.limit(10){from}",
                "limit": 25,
                "access_token": access_token,
            },
            timeout=12,
        )
        if resp.status_code == 200:
            return resp.json().get("data", [])
    except Exception as e:
        print(f"Notice: Exception fetching comments for {video_id}: {redact_url_secrets(e)}")
    return []


def _page_already_replied_on_fb(comm: dict, page_id: str) -> bool:
    """Server-side guard: returns True if our Page already posted a reply under this comment."""
    sub = (comm.get("comments") or {}).get("data") or []
    for r in sub:
        rf = r.get("from") or {}
        if rf.get("id") and str(rf.get("id")) == str(page_id):
            return True
    return False

def post_public_comment_reply(comment_id, reply_text, access_token):
    """
    Posts a public reply directly underneath the viewer's comment.
    API: POST https://graph.facebook.com/v19.0/{comment_id}/comments
    """
    url = f"https://graph.facebook.com/v19.0/{comment_id}/comments"
    payload = {
        "message": reply_text,
        "access_token": access_token
    }
    try:
        resp = _session.post(url, data=payload, timeout=15)
        if resp.status_code in (200, 201):
            return {"success": True, "reply_id": resp.json().get("id")}
        else:
            return {"success": False, "error": resp.text, "status_code": resp.status_code}
    except Exception as e:
        return {"success": False, "error": str(e)}

def post_private_messenger_reply(comment_id, reply_text, access_token):
    """
    Sends a DIRECT private Messenger message to the person who commented!
    Meta-approved feature: Allows Pages to send one direct private message
    in response to any post/reel comment.
    API: POST https://graph.facebook.com/v19.0/{comment_id}/private_replies
    """
    url = f"https://graph.facebook.com/v19.0/{comment_id}/private_replies"
    payload = {
        "message": reply_text,
        "access_token": access_token
    }
    try:
        resp = _session.post(url, data=payload, timeout=15)
        if resp.status_code in (200, 201):
            return {"success": True, "result": resp.json()}
        else:
            return {"success": False, "error": resp.text, "status_code": resp.status_code}
    except Exception as e:
        return {"success": False, "error": str(e)}

def run_christian_comment_reply_cycle(send_private_dms=False, max_replies_per_cycle=10):
    """
    Scans recent 'Jesus Hears You' reels for new viewer comments,
    generates personalized pastoral replies with Gemini,
    and publishes replies automatically!
    """
    if not CHRISTIAN_FB_PAGE_ID or not CHRISTIAN_FB_ACCESS_TOKEN:
        return {
            "success": False,
            "error": "Facebook Page credentials not configured for Jesus Hears You."
        }

    print("\n✝️ ========================================================")
    print("✝️ Jesus Hears You AI Comment Responder: Scanning for new comments...")
    print("✝️ ========================================================\n")

    video_ids = fetch_recent_christian_video_ids(max_videos=6)
    if not video_ids:
        print("Notice: No published video IDs found in history or Facebook API.")
        return {"success": True, "replied_count": 0, "message": "No active videos found to scan."}

    replied_count = 0
    results = []

    for vid in video_ids:
        if replied_count >= max_replies_per_cycle:
            break

        comments = fetch_comments_for_video(vid, CHRISTIAN_FB_ACCESS_TOKEN)
        for comm in comments:
            cid = comm.get("id")
            text = (comm.get("message") or "").strip()
            sender = comm.get("from") or {}
            sender_id = sender.get("id")
            sender_name = sender.get("name") or "Friend"

            # 1. Skip if missing id, already replied locally, or already replied on FB servers
            if not cid or is_comment_already_replied(cid) or _page_already_replied_on_fb(comm, CHRISTIAN_FB_PAGE_ID):
                continue

            # 2. Skip if comment was made by the Page itself
            if sender_id and str(sender_id) == str(CHRISTIAN_FB_PAGE_ID):
                continue

            # 3. Enforce strict 1-reply-per-person-per-post rule
            if has_replied_to_person_on_post(vid, sender_id, sender_name):
                continue

            # 4. Skip empty comments
            if not text:
                continue

            print(f"💬 Found new comment on Video {vid} from {sender_name}: '{text[:60]}'...")

            # 4. Generate AI pastoral reply with Gemini
            ai_reply = generate_pastoral_ai_reply(text, commenter_name=sender_name)
            if not ai_reply:
                continue

            print(f"🤖 Generated AI Reply: '{ai_reply}'")

            # 5. Post Public Reply
            pub_res = post_public_comment_reply(cid, ai_reply, CHRISTIAN_FB_ACCESS_TOKEN)
            
            # 6. Optionally Send Private Messenger DM (if enabled)
            if send_private_dms:
                private_msg = f"God bless you {sender_name}! Thank you for watching 'Jesus Hears You'. Here is our prayer for you: {ai_reply}"
                post_private_messenger_reply(cid, private_msg, CHRISTIAN_FB_ACCESS_TOKEN)

            if pub_res.get("success"):
                record_replied_comment(
                    comment_id=cid,
                    original_text=text,
                    reply_text=ai_reply,
                    commenter_name=sender_name,
                    post_id=vid,
                    reply_type="public",
                    commenter_id=sender_id,
                )
                replied_count += 1
                results.append({
                    "comment_id": cid,
                    "sender": sender_name,
                    "comment": text,
                    "reply": ai_reply,
                    "status": "Replied Successfully"
                })
                print(f"✅ Successfully replied to {sender_name}!")
            else:
                err_msg = pub_res.get("error", "")
                results.append({
                    "comment_id": cid,
                    "sender": sender_name,
                    "comment": text,
                    "reply": ai_reply,
                    "status": f"Failed: {err_msg[:80]}"
                })
                print(f"⚠️ Could not post reply: {err_msg}")

            time.sleep(1.5)  # Safe rate-limiting pause between comments

    print(f"\n🎉 Comment reply cycle complete! Replied to {replied_count} comments.\n")
    return {
        "success": True,
        "replied_count": replied_count,
        "results": results
    }


SEED_PRAYER_COMMENTS = [
    "🙏 Heavenly Father, I pray for everyone reading this right now. If you need a breakthrough in your health, finances, or family this week, write AMEN and your prayer request below. Jesus hears you! ❤️",
    "🕊️ Jesus said: 'Come to Me, all you who are weary, and I will give you rest.' Whatever burden you carried into today, leave it here in the comments. Type AMEN to surrender it! 🙏✨",
    "✨ May God open doors for you this week that no man can shut. If you receive this divine favor over your household, declare AMEN and tag someone you love! ❤️",
    "🛡️ Praying Psalm 91 protection over every single person watching this right now. No weapon formed against your family shall prosper. Type AMEN in Jesus' mighty name! 🙏",
    "💖 God sees your silent tears and hears your quiet prayers. Healing, unexpected peace, and restoration are coming to your life. Type AMEN to claim it! ✝️"
]

def post_seed_prayer_comment(video_id, category_id=None, headline=None, verse_reference=None, engagement_question=None):
    """
    Posts an immediate story-specific seed prayer comment from the Page
    right after a Reel is published on Facebook to trigger early comment velocity.
    """
    if not video_id or not CHRISTIAN_FB_PAGE_ID or not CHRISTIAN_FB_ACCESS_TOKEN:
        print("Notice: Missing video ID or Facebook Page credentials for seed prayer comment.")
        return {"success": False, "error": "Missing video ID or Page credentials."}

    import random
    if engagement_question and (verse_reference or headline):
        ref_part = f"({verse_reference}) " if verse_reference else ""
        seed_msg = f"🙏 {ref_part}{engagement_question.strip()} — Drop your prayer or type AMEN below! ✝️"
    elif engagement_question:
        seed_msg = f"🙏 {engagement_question.strip()}"
    else:
        seed_msg = random.choice(SEED_PRAYER_COMMENTS)
    try:
        from long_form_scheduler import get_latest_long_form_url
        lf_url = get_latest_long_form_url("christian", "facebook")
        if lf_url:
            seed_msg += f"\n\n📺 Watch today's full prayer & scripture reflection: {lf_url}"
    except Exception:
        pass
    url = f"https://graph.facebook.com/v19.0/{video_id}/comments"
    payload = {
        "message": seed_msg,
        "access_token": CHRISTIAN_FB_ACCESS_TOKEN
    }

    try:
        resp = _session.post(url, data=payload, timeout=15)
        if resp.status_code == 200:
            comm_data = resp.json()
            comm_id = comm_data.get("id")
            print(f"🎉 Seed Prayer Comment posted on Reel {video_id}: ID {comm_id}")
            record_replied_comment(
                comment_id=comm_id,
                original_text="Seed Prayer Booster",
                reply_text=seed_msg,
                commenter_name="Jesus Hears You",
                post_id=video_id,
                reply_type="seed_comment"
            )
            return {"success": True, "comment_id": comm_id}
        else:
            print(f"Notice: Failed to post seed prayer comment: {resp.text}")
            return {"success": False, "error": resp.text, "status_code": resp.status_code}
    except Exception as e:
        print(f"Notice: Seed comment notice: {e}")
        return {"success": False, "error": str(e)}


def post_news_seed_comment(video_id, engagement_question=None, headline=None):
    """Post a story-specific Tamil discussion question as the first FB comment on a News Reel."""
    if not video_id or not FB_PAGE_ID or not FB_ACCESS_TOKEN:
        return {"success": False, "error": "Missing News FB credentials or video_id."}
    debate_defaults = [
        "நீங்கள் இதை ஆதரிக்கிறீர்களா? YES / NO என்று கமெண்ட் செய்யுங்கள் 👇",
        "இது சரியான முடிவா, தவறான முடிவா? உங்கள் கருத்தை கீழே பதிவிடுங்கள் 👇",
        "இதற்கு உங்கள் மதிப்பெண் என்ன? 1 முதல் 10 வரை கமெண்ட் செய்யுங்கள் 👇",
        "இந்த விஷயத்தில் யார் பக்கம் நியாயம்? உங்கள் கருத்தை பகிருங்கள் 👇",
    ]
    q = (engagement_question or "").strip() or random.choice(debate_defaults)
    if headline and len(headline.strip()) < 90:
        msg = f"💬 {headline.strip()}\n\n{q}"
    else:
        msg = f"💬 {q}"
    try:
        from long_form_scheduler import get_latest_long_form_url
        lf_url = get_latest_long_form_url("news", "facebook")
        if lf_url:
            msg += f"\n\n📺 இன்றைய முழு செய்தித் தொகுப்பு: {lf_url}"
    except Exception:
        pass
    try:
        resp = _session.post(
            f"https://graph.facebook.com/v19.0/{video_id}/comments",
            data={"message": msg, "access_token": FB_ACCESS_TOKEN},
            timeout=15,
        )
        if resp.status_code == 200:
            cid = resp.json().get("id")
            record_replied_comment(cid, "News Seed Booster", msg, "செய்தி மையம்", video_id, "news_seed_comment")
            print(f"🎉 News FB Seed Comment posted on Reel {video_id}: ID {cid}")
            return {"success": True, "comment_id": cid}
        return {"success": False, "error": resp.text, "status_code": resp.status_code}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _run_page_comment_reply_cycle(
    page_id: str,
    access_token: str,
    reply_fn,
    reply_type_prefix: str,
    default_name: str,
    max_posts: int = 6,
    history_file: str | None = None,
) -> dict:
    """Shared FB Page video/reel comment scan + 1-reply-per-person responder."""
    if not page_id or not access_token:
        return {"success": False, "error": f"FB credentials not configured for {reply_type_prefix}."}

    video_ids: list[str] = []
    try:
        v_resp = _session.get(
            f"https://graph.facebook.com/v19.0/{page_id}/videos",
            params={"fields": "id,description", "limit": max_posts, "access_token": access_token},
            timeout=12,
        )
        if v_resp.status_code != 200 and not history_file:
            return {"success": False, "error": v_resp.text}
        if v_resp.status_code == 200:
            video_ids.extend(str(v.get("id")) for v in v_resp.json().get("data", []) if v.get("id"))
    except Exception as e:
        if not history_file:
            return {"success": False, "error": str(e)}

    if history_file and len(video_ids) < max_posts and os.path.exists(history_file):
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                for h in (json.load(f) or []):
                    vid = h.get("fb_video_id")
                    if vid and str(vid) not in video_ids:
                        video_ids.append(str(vid))
        except Exception:
            pass

    replied_count = 0
    for vid in video_ids[:max_posts]:
        comments = fetch_comments_for_video(vid, access_token)
        for c in comments:
            cid = c.get("id")
            from_obj = c.get("from") or {}
            sender_id = from_obj.get("id")
            sender = from_obj.get("name") or default_name
            if not cid or str(sender_id or "") == str(page_id) or is_comment_already_replied(cid) or _page_already_replied_on_fb(c, page_id):
                continue
            if has_replied_to_person_on_post(vid, sender_id, sender):
                continue
            text = (c.get("message") or "").strip()
            if not text:
                continue
            reply = reply_fn(text, commenter_name=sender)
            if not reply:
                continue
            pub_res = post_public_comment_reply(cid, reply, access_token)
            if pub_res.get("success"):
                record_replied_comment(cid, text, reply, sender, vid, reply_type_prefix, commenter_id=sender_id)
                replied_count += 1
                time.sleep(1.2)
    return {"success": True, "replied_count": replied_count}


def run_news_comment_reply_cycle(max_posts=6):
    """Scan recent Tamil News FB Reels and reply to unanswered viewer comments with Gemini."""
    try:
        from youtube_comment_bot import generate_news_ai_reply
    except Exception:
        generate_news_ai_reply = None

    def _news_reply(comment_text, commenter_name=None):
        if generate_news_ai_reply:
            return generate_news_ai_reply(comment_text, commenter_name=commenter_name)
        return "உங்கள் கருத்துக்கு நன்றி! தொடர்ந்து செய்திகளுடன் இணைந்திருங்கள்."

    return _run_page_comment_reply_cycle(
        page_id=FB_PAGE_ID,
        access_token=FB_ACCESS_TOKEN,
        reply_fn=_news_reply,
        reply_type_prefix="news_fb_public",
        default_name="நண்பரே",
        max_posts=max_posts,
    )


def run_wealth_comment_reply_cycle(max_posts=6):
    """Scan recent WealthPulse AI FB Reels and reply to unanswered viewer comments."""
    return _run_page_comment_reply_cycle(
        page_id=WEALTH_FB_PAGE_ID,
        access_token=WEALTH_FB_ACCESS_TOKEN,
        reply_fn=generate_wealth_ai_reply,
        reply_type_prefix="wealth_fb_public",
        default_name="Friend",
        max_posts=max_posts,
        history_file=os.path.join(BASE_DIR, "wealth_history.json"),
    )


if __name__ == "__main__":
    import sys
    mode = (sys.argv[1] if len(sys.argv) > 1 else "christian").strip().lower()
    if mode == "news":
        print("📰 Running AI Comment Bot on Tamil News Facebook page...")
        print("Result:", run_news_comment_reply_cycle())
    elif mode == "wealth":
        print("💰 Running AI Comment Bot on WealthPulse AI Facebook page...")
        print("Result:", run_wealth_comment_reply_cycle())
    else:
        print("✝️ Running AI Comment Bot on Jesus Hears You Facebook page...")
        print("Result:", run_christian_comment_reply_cycle(send_private_dms=False))
