# auto_youtube.py - Long-form YouTube automation: EN/HI + 8-min Guard + uploadLimitExceeded Safe Exit + Motion Graphics + AI + Trends
import os
import re
import html
import json
import time
import math
import random
import asyncio
import textwrap
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

import edge_tts
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, features
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

HISTORY_FILE = "used_topics.json"

# Long-form only (auto_shorts.py handles Shorts separately)
UPLOAD_LONG_VIDEO = True
UPLOAD_SHORT = False

# Alternating language schedule (uses len(used_topics) % len(ALTERNATE_LANGUAGES))
# ["en", "hi"] -> English, Hindi, English, Hindi...
# (Change to ["en", "en", "hi"] if you ever want 2 English videos per 1 Hindi video)
ALTERNATE_LANGUAGES = ["en", "hi"]

# Live trend settings (uses optional YT_API_KEY secret; falls back to evergreen if unset)
USE_TRENDS_RATIO = 0.75   # 75% trending angles, 25% evergreen topics
TREND_LOOKBACK_DAYS = 7   # Look at top-viewed videos published in the last 7 days

# Option 3: Free Pollinations Classic AI images (no API key required)
ENABLE_POLLINATIONS = True
POLLINATIONS_MAX_IMAGES = 3         # 1 hero/thumbnail + up to 2 chapter scenes
POLLINATIONS_COOLDOWN_SECONDS = 48  # Respect 1 image per 45s per IP Classic limit
POLLINATIONS_TIMEOUT_SECONDS = 55
POLLINATIONS_CROP_MARGIN = 0.07     # Trim 7% outer margin to drop any corner logo badge

# Video rendering dimensions (FFmpeg-powered for smooth animation & low CPU usage)
VIDEO_W, VIDEO_H = 1280, 720
BG_W, BG_H = 1600, 900              # 1.25x supersampled canvas for smooth zoompan
FPS = 24
MAX_SCENES = 44

# 8-minute minimum duration guard (enables mid-roll ads once monetized)
LONG_MIN_SECONDS = 490.0            # 8m 10s safety buffer above YouTube's 8:00 (480s) mark
LONG_MIN_WORDS_BY_LANG = {"en": 1280, "hi": 1350}
LONG_MAX_EXTENSION_PASSES = 2       # Up to 2 pre-TTS word expansions & 2 post-TTS audio top-ups

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation workflows, and prompt engineering that save time or make money"),
    ("FINANCE", "Personal finance, tax-saving strategies, credit scores, and escaping paycheck-to-paycheck living"),
    ("INVESTING", "Index funds, dividend investing, compounding, and beginner wealth-building mistakes"),
    ("BUSINESS", "Low-cost online side hustles, digital products, and scalable passive income ideas"),
    ("PRODUCTIVITY", "High-income skills, career growth hacks, and time-management systems for professionals")
]

BADGE_HI = {
    "AI & TECH": "AI और टेक",
    "FINANCE": "फाइनेंस",
    "INVESTING": "निवेश",
    "BUSINESS": "बिजनेस",
    "PRODUCTIVITY": "प्रोडक्टिविटी",
}

UI_LABELS = {
    "en": {"key_takeaway": "KEY TAKEAWAY", "highlight": "HIGHLIGHT", "section": "SECTION", "of": "OF", "key_stat": "KEY STAT", "step": "STEP"},
    "hi": {"key_takeaway": "मुख्य बिंदु", "highlight": "मुख्य", "section": "भाग", "of": "/", "key_stat": "अहम आंकड़ा", "step": "चरण"},
}

TRENDING_QUERIES_EN = {
    "AI & TECH": ["free AI tools", "AI automation workflow", "new AI app update", "ChatGPT Gemini tips"],
    "FINANCE": ["personal finance tips", "tax saving strategy", "credit score tips", "money saving rules"],
    "INVESTING": ["index fund investing", "dividend investing", "stock market beginner", "wealth building strategy"],
    "BUSINESS": ["AI side hustle", "online business ideas", "passive income ideas", "digital products business"],
    "PRODUCTIVITY": ["productivity system", "high income skills", "time management tips", "career growth strategy"]
}

TRENDING_QUERIES_HI = {
    "AI & TECH": ["AI tools hindi", "free AI website hindi", "ChatGPT Gemini tips hindi", "AI se paise kamaye"],
    "FINANCE": ["personal finance hindi", "tax saving tips hindi", "credit score hindi", "money management hindi"],
    "INVESTING": ["share market hindi", "SIP mutual fund hindi", "stock market beginner hindi", "investing tips hindi"],
    "BUSINESS": ["side hustle hindi", "online business ideas hindi", "passive income hindi", "AI business hindi"],
    "PRODUCTIVITY": ["productivity tips hindi", "time management hindi", "high income skills hindi", "study focus tips hindi"]
}

DEFAULT_VISUAL_THEMES = {
    "AI & TECH": [
        "futuristic glowing neural network laptop desk dark blue neon studio lighting photorealistic no text",
        "minimalist holographic circuit paths glowing cyan dark workspace cinematic lighting no text",
        "modern developer workstation glowing monitors night bokeh depth of field no text",
    ],
    "FINANCE": [
        "modern dark desk brass coin stacks sleek laptop emerald glow moody cinematic photography no text",
        "glass financial district skyscrapers blue hour dusk dramatic reflection aerial photography no text",
        "minimalist leather wallet notebook calculator warm spotlight dark slate desk editorial photo no text",
    ],
    "INVESTING": [
        "abstract glowing golden upward light waves dark obsidian backdrop macro cinematic render no text",
        "glass hourglass filled with glowing gold dust dark moody studio lighting photorealistic no text",
        "modern glass office overlooking city skyline sunrise warm golden light minimalist photography no text",
    ],
    "BUSINESS": [
        "sleek minimalist home office warm desk lamp coffee laptop dusk creative studio photography no text",
        "futuristic glowing global network nodes dark indigo backdrop cinematic 3d render no text",
        "entrepreneur dark studio workspace two monitors soft amber lighting architectural photo no text",
    ],
    "PRODUCTIVITY": [
        "calm minimalist wooden desk sleek notebook mechanical keyboard warm sunrise light dark room no text",
        "modern architectural library soft golden shafts of light dramatic depth photorealistic no text",
        "minimalist dark desk geometric clock lamp warm dramatic lighting editorial photography no text",
    ]
}

VOICE_FALLBACKS_BY_LANG = {
    "en": ["en-US-AndrewNeural", "en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-BrianNeural"],
    "hi": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
}
VOICE_RATE_BY_LANG = {"en": "+2%", "hi": "+0%"}
TTS_CHUNK_MAX_CHARS = 1200
TTS_CHUNK_RETRIES = 2
TTS_CHUNK_DELAY = 0.6

PALETTES = [
    {"bg1": (9, 17, 36), "bg2": (18, 38, 68), "panel": (14, 24, 46), "accent": (56, 189, 248), "accent2": (14, 165, 233), "hex": "0x38bdf8"},
    {"bg1": (8, 24, 26), "bg2": (14, 48, 44), "panel": (12, 30, 32), "accent": (52, 211, 153), "accent2": (16, 185, 129), "hex": "0x34d399"},
    {"bg1": (20, 18, 16), "bg2": (44, 34, 20), "panel": (28, 24, 20), "accent": (251, 191, 36), "accent2": (245, 158, 11), "hex": "0xfbbf24"},
    {"bg1": (18, 14, 32), "bg2": (40, 26, 68), "panel": (25, 19, 44), "accent": (167, 139, 250), "accent2": (139, 92, 246), "hex": "0xa78bfa"},
]

DEVANAGARI_RUN_RE = re.compile(r"([\u0900-\u097f\u200c\u200d\u20b9]+(?:\s+[\u0900-\u097f\u200c\u200d\u20b9]+)*)")

def load_used_topics():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                return data if isinstance(data, list) else []
            except json.JSONDecodeError:
                return []
    return []

def save_used_topic(title):
    topics = load_used_topics()
    topics.append(title)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, indent=2, ensure_ascii=False)

def choose_next_language(used_topics):
    if not ALTERNATE_LANGUAGES:
        return "en"
    return ALTERNATE_LANGUAGES[len(used_topics) % len(ALTERNATE_LANGUAGES)]

def is_too_similar(candidate, used_titles):
    stop = {
        "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
        "from", "into", "free", "best", "top", "new", "tips", "guide", "you", "can",
        "के", "का", "की", "में", "है", "हैं", "से", "को", "और", "पर", "यह", "वह",
        "कैसे", "क्या", "क्यों", "एक", "भी", "करें", "लिए", "हो", "hindi", "mein",
    }
    tok_re = r"[\u0900-\u097f]+|[a-z0-9]+"
    cand_words = set(re.findall(tok_re, candidate.lower())) - stop
    if not cand_words:
        return False
    for old in used_titles[-100:]:
        old_words = set(re.findall(tok_re, old.lower())) - stop
        if not old_words:
            continue
        if len(cand_words & old_words) / min(len(cand_words), len(old_words)) >= 0.7:
            return True
    return False

def fetch_trending_titles(badge, used_titles, lang="en", video_duration="medium"):
    api_key = os.environ.get("YT_API_KEY", "").strip()
    if not api_key:
        print("YT_API_KEY not found - falling back to evergreen topic generation.")
        return [], None
    if random.random() > USE_TRENDS_RATIO:
        print("Scheduled evergreen run (mixing evergreen with trends).")
        return [], None

    query_map = TRENDING_QUERIES_HI if lang == "hi" else TRENDING_QUERIES_EN
    query = random.choice(query_map[badge])
    published_after = (datetime.now(timezone.utc) - timedelta(days=TREND_LOOKBACK_DAYS)).strftime("%Y-%m-%dT00:00:00Z")
    try:
        yt_public = build("youtube", "v3", developerKey=api_key)
        kwargs = {
            "part": "snippet", "q": query, "type": "video", "order": "viewCount",
            "publishedAfter": published_after, "relevanceLanguage": lang,
            "videoDuration": video_duration, "maxResults": 12,
        }
        if lang == "hi":
            kwargs["regionCode"] = "IN"
        search_resp = yt_public.search().list(**kwargs).execute()
        video_ids = [item["id"]["videoId"] for item in search_resp.get("items", []) if item.get("id", {}).get("videoId")]
        if not video_ids:
            print(f"No recent {lang.upper()} trend hits for '{query}' - falling back to evergreen.")
            return [], query
        stats_resp = yt_public.videos().list(part="snippet,statistics", id=",".join(video_ids)).execute()
        items = []
        for v in stats_resp.get("items", []):
            title = html.unescape(v.get("snippet", {}).get("title", "")).strip()
            views = int(v.get("statistics", {}).get("viewCount", 0) or 0)
            if title and not is_too_similar(title, used_titles):
                items.append((views, title))
        items.sort(key=lambda x: x[0], reverse=True)
        top = [f"- {t} ({v:,} views)" for v, t in items[:8]]
        print(f"Found {len(top)} live {lang.upper()} trending references for '{query}' ({badge}).")
        return top, query
    except Exception as e:
        print(f"Trend lookup skipped ({e}) - falling back to evergreen.")
        return [], query

MODEL_FALLBACKS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
]
RETRY_PASSES = 2
RETRY_PASS_DELAY_SECONDS = 20
MODEL_SWITCH_DELAY_SECONDS = 3

def _parse_json_response(raw_text):
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    return json.loads(text)

def _is_retryable_gemini_error(err):
    code = getattr(err, "code", None)
    if code in (401, 403):
        return False
    if code in (404, 408, 429, 500, 502, 503, 504):
        return True
    msg = str(err).lower()
    retry_tokens = (
        "503", "unavailable", "high demand", "overloaded",
        "429", "resource_exhausted", "quota", "rate limit",
        "500", "502", "504", "404", "not found", "temporarily", "timed out"
    )
    return any(tok in msg for tok in retry_tokens)

def generate_json_with_fallback(client, prompt, required_keys, non_empty_key=None):
    last_error = None
    for attempt in range(1, RETRY_PASSES + 1):
        for idx, model_name in enumerate(MODEL_FALLBACKS):
            try:
                print(f"Generating script with {model_name} (pass {attempt}/{RETRY_PASSES})...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config={"response_mime_type": "application/json"}
                )
                data = _parse_json_response(response.text)
                if not isinstance(data, dict):
                    raise ValueError("Model returned non-object JSON.")
                missing = [k for k in required_keys if k not in data]
                if missing:
                    raise ValueError(f"Missing keys in JSON response: {missing}")
                if non_empty_key and not str(data.get(non_empty_key, "")).strip():
                    raise ValueError(f"Empty '{non_empty_key}' in JSON response.")
                print(f"Script generated successfully with {model_name}.")
                return data
            except (json.JSONDecodeError, ValueError) as e:
                last_error = e
                print(f"{model_name} returned invalid JSON/payload ({e}); trying next model...")
            except Exception as e:
                last_error = e
                if not _is_retryable_gemini_error(e):
                    raise
                print(f"{model_name} unavailable ({e}); trying next model...")
            if idx < len(MODEL_FALLBACKS) - 1:
                time.sleep(MODEL_SWITCH_DELAY_SECONDS)
        if attempt < RETRY_PASSES:
            print(f"All Gemini models busy; waiting {RETRY_PASS_DELAY_SECONDS}s before retry pass {attempt + 1}...")
            time.sleep(RETRY_PASS_DELAY_SECONDS)
    raise RuntimeError(f"All Gemini fallback models failed after {RETRY_PASSES} passes. Last error: {last_error}")

def generate_script_and_metadata(used_topics, lang="en"):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_list = "\n".join(f"- {t}" for t in used_topics[-100:]) if used_topics else "None yet."
    trend_lines, trend_query = fetch_trending_titles(badge, used_topics, lang=lang, video_duration="medium")

    if trend_lines:
        trend_block = (
            f"LIVE YOUTUBE TRENDING VIDEOS (past {TREND_LOOKBACK_DAYS} days for '{trend_query}'):\n"
            + "\n".join(trend_lines)
            + "\n\nPick ONE high-interest theme or viewer problem behind these top-viewed videos and craft a completely ORIGINAL, "
            "practical 8-to-9 minute explainer video targeting the same audience demand. Do NOT copy any title word-for-word "
            "and do NOT invent unverified breaking news, prices, or release dates."
        )
    else:
        trend_block = f"Invent a completely NEW, specific, evergreen high-search-volume YouTube explainer video topic in this category: {category_desc}."

    if lang == "hi":
        lang_rules = (
            "LANGUAGE: Write 'title', 'thumb_text', 'description', and 'script' in natural, conversational HINDI "
            "using Devanagari script (e.g., 'आज हम जानेंगे...'), as spoken by popular Indian finance and tech creators. "
            "Keep familiar English acronyms and terms like AI, SIP, EMI, UPI, ETF, ROI, ChatGPT, and numbers like ₹50,000 or 10% naturally where appropriate. "
            "Use Devanagari danda (।) or question mark (?) at the end of Hindi sentences. "
            "Target Hindi-speaking viewers in India. Keep 'image_prompts' STRICTLY in ENGLISH for best image quality."
        )
        title_spec = "high-CTR Hindi SEO title in Devanagari under 65 characters (may include AI, SIP, etc.)"
        thumb_spec = "2 to 4 punchy Hindi words in Devanagari (may include short acronyms like AI/SIP or ₹ numbers)"
        desc_spec = "4-line Hindi YouTube description in Devanagari summarizing what viewers will learn, plus 5 relevant hashtags"
        tags_spec = "list of 10 high-search-volume Hindi and Hinglish tags"
        script_spec = "a detailed 1,400-to-1,600-word spoken narration script (must comfortably fill 8.5 to 10 minutes aloud) in natural conversational Hindi (Devanagari script), plain text only. Start with a strong 15-second hook, cover 7 to 9 detailed numbered points with relatable Indian real-world examples (INR/₹ figures, step-by-step walkthroughs, common mistakes), and end with a subscribe call to action. Do NOT summarize briefly. End sentences with । or ? or !. No stage directions, no markdown, no bullet symbols."
    else:
        lang_rules = "LANGUAGE: Write in clear, natural global English targeting US/UK/Canada/India audiences."
        title_spec = "high-CTR SEO title under 65 characters"
        thumb_spec = "3 to 4 punchy ALL-CAPS words for the thumbnail"
        desc_spec = "4-line YouTube description explaining what viewers will learn, plus 5 relevant hashtags"
        tags_spec = "list of 10 high-search-volume tags"
        script_spec = "a detailed 1,350-to-1,550-word spoken narration script (must comfortably fill 8.5 to 10 minutes aloud) in plain text. Start with a strong 15-second hook, cover 7 to 9 detailed numbered points with practical real-world examples, and end with a call to subscribe. Do NOT summarize briefly. No stage directions, no markdown, no bullet symbols."

    prompt = f"""
    {trend_block}
    (Randomness seed: {seed})

    {lang_rules}

    STRICT RULE - Do NOT repeat, reword, or closely overlap with any of these previously published video titles:
    {avoid_list}

    Return ONLY valid JSON with these exact keys:
    - "title": {title_spec}
    - "thumb_text": {thumb_spec}
    - "description": {desc_spec}
    - "tags": {tags_spec}
    - "image_prompts": list of 3 concise cinematic horizontal 16:9 image prompts written strictly in ENGLISH (12 to 18 words each) representing distinct visual scenes for this topic. Describe moody dark-lit scenes, objects, workspaces, or abstract concepts with dramatic accent lighting. STRICTLY NO text, NO words, NO letters, NO numbers, NO watermarks, NO logos.
    - "script": {script_spec}
    """
    data = generate_json_with_fallback(
        client, prompt,
        required_keys=("title", "thumb_text", "description", "tags", "script"),
        non_empty_key="script"
    )
    data["badge"] = badge
    data["badge_display"] = BADGE_HI[badge] if lang == "hi" else badge
    data["lang"] = lang
    return data

def generate_script_extension(title, existing_script, needed_words, lang="en", badge="FINANCE"):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    needed_words = max(200, min(850, int(needed_words)))
    tail_excerpt = existing_script[-1200:].strip()

    if lang == "hi":
        prompt = f"""
        You are extending a Hindi YouTube explainer video script titled: "{title}" (category: {badge}).
        The script generated so far is too short to reach YouTube's 8-minute mid-roll threshold.

        End of the script so far (DO NOT repeat these exact lines):
        {tail_excerpt}

        Write ONE seamless continuation section in natural, conversational HINDI (Devanagari script, plain text only) of STRICTLY {needed_words} to {needed_words + 120} words.
        - Open naturally as a bonus deep-dive transition (for example, covering bonus strategies, common mistakes Indians make, a step-by-step ₹ example, and quick FAQs).
        - Keep natural terms like AI, SIP, EMI, UPI, ETF, ROI, and ₹ figures where helpful.
        - End sentences with । or ? or !. No markdown, no bullet symbols, no stage directions.
        - Finish with a brief natural subscribe reminder.

        Return ONLY valid JSON with one key:
        - "extra_script": the plain-text Hindi continuation narration
        """
    else:
        prompt = f"""
        You are extending a YouTube explainer video script titled: "{title}" (category: {badge}).
        The script generated so far is too short to reach YouTube's 8-minute mid-roll threshold.

        End of the script so far (DO NOT repeat these exact lines):
        {tail_excerpt}

        Write ONE seamless continuation section in clear, natural English (plain text only) of STRICTLY {needed_words} to {needed_words + 120} words.
        - Open naturally as a bonus deep-dive transition (for example, bonus strategies, common mistakes to avoid, a concrete numerical walkthrough, and quick FAQs).
        - Plain spoken narration only: no markdown, no bullet symbols, no stage directions.
        - Finish with a brief natural subscribe reminder.

        Return ONLY valid JSON with one key:
        - "extra_script": the plain-text English continuation narration
        """
    data = generate_json_with_fallback(
        client, prompt,
        required_keys=("extra_script",),
        non_empty_key="extra_script"
    )
    return data["extra_script"].strip()

def expand_script_before_tts(meta, lang="en"):
    min_words = LONG_MIN_WORDS_BY_LANG.get(lang, 1280)
    script = (meta.get("script") or "").strip()
    for p in range(1, LONG_MAX_EXTENSION_PASSES + 1):
        wc = len(script.split())
        if wc >= min_words:
            break
        needed = max(260, min(750, (min_words + 140) - wc))
        print(f"Script has {wc} words (< {min_words} min for {lang.upper()}); expanding (+{needed}w, pass {p}/{LONG_MAX_EXTENSION_PASSES})...")
        try:
            extra = generate_script_extension(meta["title"], script, needed, lang=lang, badge=meta.get("badge", "FINANCE"))
            if extra:
                script = f"{script}\n\n{extra}".strip()
                meta["script"] = script
                print(f"Expanded script length: {len(script.split())} words.")
        except Exception as e:
            print(f"Pre-TTS script expansion skipped ({e}); continuing with current script.")
            break
    return meta

async def ensure_min_audio_duration(meta, audio_path="voice.mp3", lang="en"):
    dur = get_audio_duration(audio_path)
    for p in range(1, LONG_MAX_EXTENSION_PASSES + 1):
        if dur >= LONG_MIN_SECONDS:
            break
        script = (meta.get("script") or "").strip()
        wc = max(len(script.split()), 1)
        actual_wps = min(3.3, max(1.8, wc / max(dur, 1.0)))
        shortfall = (LONG_MIN_SECONDS + 20.0) - dur
        needed_words = max(220, min(850, int(round(shortfall * actual_wps))))
        print(
            f"Audio is {dur:.1f}s (< {LONG_MIN_SECONDS:.0f}s target); generating bonus section "
            f"(~{needed_words} words, pass {p}/{LONG_MAX_EXTENSION_PASSES})..."
        )
        extra_mp3 = f"voice_extra_{p}.mp3"
        merged_mp3 = f"voice_merged_{p}.mp3"
        try:
            extra_text = generate_script_extension(meta["title"], script, needed_words, lang=lang, badge=meta.get("badge", "FINANCE"))
            if not extra_text:
                break
            await generate_voiceover(extra_text, output_path=extra_mp3, lang=lang)
            _concat_mp3_files([audio_path, extra_mp3], merged_mp3)
            os.replace(merged_mp3, audio_path)
            meta["script"] = f"{script}\n\n{extra_text}".strip()
            dur = get_audio_duration(audio_path)
            print(f"Extended audio duration: {dur:.1f}s ({len(meta['script'].split())} words total).")
        except Exception as e:
            print(f"Audio length top-up skipped ({e}); proceeding with {dur:.1f}s audio.")
            break
        finally:
            _cleanup_files([extra_mp3, merged_mp3])
    return dur

# ---------------- Option 3: Pollinations Classic Free AI Images ----------------

class PollinationsFetcher:
    def __init__(self, enabled=ENABLE_POLLINATIONS, max_images=POLLINATIONS_MAX_IMAGES):
        self.enabled = enabled
        self.max_images = max_images
        self.last_call_ts = 0.0
        self.disabled_reason = None
        self.fetched_count = 0

    def fetch_image(self, prompt, out_path, width=768, height=432):
        if not self.enabled or self.disabled_reason or self.fetched_count >= self.max_images:
            return None
        if self.last_call_ts > 0:
            wait_sec = POLLINATIONS_COOLDOWN_SECONDS - (time.time() - self.last_call_ts)
            if wait_sec > 0:
                print(f"Waiting {wait_sec:.0f}s for Pollinations cooldown...")
                time.sleep(wait_sec)

        clean_prompt = re.sub(r"[^a-zA-Z0-9 ,.-]+", " ", (prompt or "")).strip()[:220]
        if len(clean_prompt) < 8:
            return None
        if "no text" not in clean_prompt.lower():
            clean_prompt += ", cinematic moody lighting, no text, no watermark"

        seed = random.randint(1000, 999999)
        encoded = urllib.parse.quote(clean_prompt, safe="")
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; AutoVideoStudio/1.0)",
                "Accept": "image/jpeg,image/png,image/*,*/*;q=0.8",
            },
        )
        self.last_call_ts = time.time()
        try:
            with urllib.request.urlopen(req, timeout=POLLINATIONS_TIMEOUT_SECONDS) as resp:
                status = getattr(resp, "status", 200)
                ctype = (resp.headers.get("Content-Type") or "").lower()
                raw = resp.read()
            if status != 200 or "image" not in ctype or len(raw) < 8000:
                print(f"Pollinations unexpected response (status={status}, type={ctype}, bytes={len(raw)}).")
                return None

            tmp_path = out_path + ".raw"
            with open(tmp_path, "wb") as f:
                f.write(raw)
            try:
                with Image.open(tmp_path) as im:
                    rgb = im.convert("RGB")
                    if float(np.asarray(rgb, dtype=np.float32).std()) < 6.0:
                        print("Pollinations returned a nearly blank image; skipping.")
                        return None
                    rgb.save(out_path, quality=95)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            self.fetched_count += 1
            print(f"Fetched Pollinations AI image #{self.fetched_count}: {out_path} ({len(raw) // 1024} KB)")
            return out_path
        except urllib.error.HTTPError as e:
            if e.code == 402:
                self.disabled_reason = "HTTP 402 Payment Required"
                print("Pollinations Classic returned HTTP 402; switching remaining scenes to Option 1 motion graphics.")
            else:
                print(f"Pollinations HTTP {e.code} ({e.reason}); using Option 1 motion graphics.")
            return None
        except Exception as e:
            print(f"Pollinations fetch skipped ({e}); using Option 1 motion graphics.")
            return None

def prepare_visual_prompts(meta):
    badge = meta.get("badge", "AI & TECH")
    prompts = []
    raw_list = meta.get("image_prompts")
    if isinstance(raw_list, list):
        for p in raw_list:
            if isinstance(p, str) and len(re.findall(r"[a-zA-Z]{3,}", p)) >= 3:
                prompts.append(p.strip())
    for d in DEFAULT_VISUAL_THEMES.get(badge, DEFAULT_VISUAL_THEMES["AI & TECH"]):
        if len(prompts) >= POLLINATIONS_MAX_IMAGES:
            break
        prompts.append(d)
    return prompts[:POLLINATIONS_MAX_IMAGES]

# ---------------- TTS Voiceover with Chunking, Hindi & Fallback ----------------

def _clean_tts_text(text):
    text = (text or "").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", " - ").replace("\u2013", " - ")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def _split_sentences(text):
    cleaned = _clean_tts_text(text)
    if not cleaned:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?।॥])\s+", cleaned) if s.strip()]

def _split_tts_chunks(text, max_chars=TTS_CHUNK_MAX_CHARS):
    sentences = _split_sentences(text)
    if not sentences:
        return []
    chunks, current = [], ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            buf = ""
            for w in sentence.split():
                cand = f"{buf} {w}".strip()
                if len(cand) <= max_chars:
                    buf = cand
                else:
                    if buf:
                        chunks.append(buf)
                    buf = w
            current = buf
            continue
        cand = f"{current} {sentence}".strip()
        if len(cand) <= max_chars:
            current = cand
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks

def _concat_mp3_files(part_paths, output_path):
    if len(part_paths) == 1:
        os.replace(part_paths[0], output_path)
        return
    concat_file = f"{os.path.splitext(output_path)[0]}_concat.txt"
    try:
        with open(concat_file, "w", encoding="utf-8") as f:
            for p in part_paths:
                safe_p = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{safe_p}'\n")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file,
                 "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k", output_path],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except subprocess.CalledProcessError:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file, "-c", "copy", output_path],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
    finally:
        if os.path.exists(concat_file):
            os.remove(concat_file)

def _cleanup_files(paths):
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass

async def generate_voiceover(text, output_path="voice.mp3", lang="en", rate=None):
    chunks = _split_tts_chunks(text, max_chars=TTS_CHUNK_MAX_CHARS)
    if not chunks:
        raise ValueError("Cannot generate voiceover from empty script text.")
    voices = VOICE_FALLBACKS_BY_LANG.get(lang, VOICE_FALLBACKS_BY_LANG["en"])
    use_rate = rate or VOICE_RATE_BY_LANG.get(lang, "+2%")
    stem = os.path.splitext(os.path.basename(output_path))[0]
    last_error = None
    for v_idx, voice in enumerate(voices):
        part_paths, voice_failed = [], False
        for c_idx, chunk in enumerate(chunks):
            part_path = f"{stem}_part_{c_idx}.mp3"
            chunk_ok = False
            for attempt in range(1, TTS_CHUNK_RETRIES + 1):
                try:
                    if os.path.exists(part_path):
                        os.remove(part_path)
                    communicate = edge_tts.Communicate(chunk, voice, rate=use_rate)
                    await communicate.save(part_path)
                    if os.path.exists(part_path) and os.path.getsize(part_path) > 0:
                        chunk_ok = True
                        break
                    raise RuntimeError("edge-tts produced an empty audio file.")
                except Exception as e:
                    last_error = e
                    _cleanup_files([part_path])
                    print(f"TTS {voice} chunk {c_idx + 1}/{len(chunks)} attempt {attempt}/{TTS_CHUNK_RETRIES} failed: {e}")
                    if attempt < TTS_CHUNK_RETRIES:
                        await asyncio.sleep(4 * attempt)
            if not chunk_ok:
                voice_failed = True
                break
            part_paths.append(part_path)
            if c_idx < len(chunks) - 1:
                await asyncio.sleep(TTS_CHUNK_DELAY)
        if not voice_failed and len(part_paths) == len(chunks):
            try:
                _concat_mp3_files(part_paths, output_path)
                if not (os.path.exists(output_path) and os.path.getsize(output_path) > 0):
                    raise RuntimeError("Concatenated voiceover file is missing or empty.")
                print(f"Voiceover generated ({lang.upper()}) with {voice} ({len(chunks)} chunk(s)).")
                return
            finally:
                _cleanup_files(part_paths)
        _cleanup_files(part_paths)
        if v_idx < len(voices) - 1:
            print(f"Switching TTS voice from {voice} to {voices[v_idx + 1]}...")
            await asyncio.sleep(3)
    try:
        from gtts import gTTS
        print(f"All Edge TTS voices failed for {lang.upper()}; falling back to gTTS backup voice...")
        tld = "co.in" if lang == "hi" else "com"
        gTTS(text=_clean_tts_text(text), lang=lang, tld=tld).save(output_path)
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            print(f"Voiceover generated with gTTS backup ({lang}).")
            return
    except ImportError:
        print("Tip: Add 'gTTS' to requirements.txt if Microsoft Edge TTS keeps throttling GitHub runner IPs.")
    except Exception as gtts_err:
        last_error = gtts_err
        print(f"gTTS fallback also failed: {gtts_err}")
    raise RuntimeError(f"Voiceover generation failed across all {lang.upper()} Edge TTS voices. Last error: {last_error}")

def get_audio_duration(audio_path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
            stderr=subprocess.DEVNULL
        ).decode().strip()
        dur = float(out)
        if dur > 0:
            return dur
    except Exception:
        pass
    from moviepy.editor import AudioFileClip
    audio = AudioFileClip(audio_path)
    dur = float(audio.duration)
    audio.close()
    return dur

# ---------------- Mixed Latin + Devanagari Typography (HarfBuzz/raqm) ----------------

def _load_font_pair(size, bold=False):
    latin_paths = (
        ["/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]
        if bold else
        ["/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
    )
    deva_paths = (
        ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
         "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
        if bold else
        ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
         "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    )
    lat = next((ImageFont.truetype(p, size) for p in latin_paths if os.path.exists(p)), None) or ImageFont.load_default()
    dev = next((ImageFont.truetype(p, size) for p in deva_paths if os.path.exists(p)), None) or lat
    return lat, dev

def check_hindi_font_support():
    raqm_ok = features.check("raqm")
    deva_ok = any(os.path.exists(p) for p in (
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    ))
    print(f"Hindi text rendering check -> raqm={raqm_ok}, devanagari_font={deva_ok}")
    if not raqm_ok or not deva_ok:
        print("Warning: Install 'fonts-noto-core' and 'libfribidi0' in workflow apt-get for proper Hindi shaping.")
    return raqm_ok and deva_ok

def _has_devanagari(text):
    return bool(re.search(r"[\u0900-\u097f]", text or ""))

def _split_script_runs(text):
    parts, pos = [], 0
    for m in DEVANAGARI_RUN_RE.finditer(text):
        if m.start() > pos:
            parts.append((False, text[pos:m.start()]))
        parts.append((True, m.group(0)))
        pos = m.end()
    if pos < len(text):
        parts.append((False, text[pos:]))
    return parts

def _measure_mixed_line(draw, text, lat_font, dev_font):
    if not text:
        return 0.0
    total = 0.0
    for is_dev, seg in _split_script_runs(text):
        total += draw.textlength(seg, font=dev_font if is_dev else lat_font)
    return total

def _draw_mixed_line(draw, x, baseline_y, text, lat_font, dev_font, fill, stroke_width=0, stroke_fill=None):
    cx = float(x)
    for is_dev, seg in _split_script_runs(text):
        fnt = dev_font if is_dev else lat_font
        if stroke_width > 0 and stroke_fill is not None:
            draw.text((cx, baseline_y), seg, font=fnt, fill=fill, anchor="ls",
                      stroke_width=stroke_width, stroke_fill=stroke_fill)
        else:
            draw.text((cx, baseline_y), seg, font=fnt, fill=fill, anchor="ls")
        cx += draw.textlength(seg, font=fnt)

def _draw_mixed_pill_text(draw, x, y, text, size, fill, bold=True, align_center_x=None):
    lat_f, dev_f = _load_font_pair(size, bold=bold)
    w = _measure_mixed_line(draw, text, lat_f, dev_f)
    lat_asc, _ = lat_f.getmetrics() if hasattr(lat_f, "getmetrics") else (size, 0)
    dev_asc, _ = dev_f.getmetrics() if hasattr(dev_f, "getmetrics") else (size, 0)
    asc = max(lat_asc, dev_asc) if _has_devanagari(text) else lat_asc
    draw_x = (align_center_x - w / 2.0) if align_center_x is not None else x
    _draw_mixed_line(draw, draw_x, y + asc, text, lat_f, dev_f, fill)
    return w

def _wrap_mixed_words(draw, text, max_w, lat_font, dev_font):
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if not cur or _measure_mixed_line(draw, cand, lat_font, dev_font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines

def fit_mixed_block(draw, text, max_w, max_h, start_size=46, min_size=22, bold=True):
    is_hi = _has_devanagari(text)
    line_mult = 1.48 if is_hi else 1.32
    for size in range(start_size, min_size - 1, -2):
        lat_f, dev_f = _load_font_pair(size, bold=bold)
        lines = _wrap_mixed_words(draw, text, max_w, lat_f, dev_f)
        line_h = int(size * line_mult)
        max_lw = max((_measure_mixed_line(draw, ln, lat_f, dev_f) for ln in lines), default=0.0)
        total_h = len(lines) * line_h
        if max_lw <= max_w and total_h <= max_h:
            return lat_f, dev_f, lines, line_h, size, max_lw, total_h
    lat_f, dev_f = _load_font_pair(min_size, bold=bold)
    lines = _wrap_mixed_words(draw, text, max_w, lat_f, dev_f)
    line_h = int(min_size * line_mult)
    max_lw = max((_measure_mixed_line(draw, ln, lat_f, dev_f) for ln in lines), default=0.0)
    return lat_f, dev_f, lines, line_h, min_size, max_lw, len(lines) * line_h

def draw_mixed_block(draw, x, top_y, lines, lat_f, dev_f, line_h, size, fill, shadow_rgba=None, shadow_offset=(0, 0)):
    lat_asc, _ = lat_f.getmetrics() if hasattr(lat_f, "getmetrics") else (size, 0)
    dev_asc, _ = dev_f.getmetrics() if hasattr(dev_f, "getmetrics") else (size, 0)
    use_hi = any(_has_devanagari(ln) for ln in lines)
    asc = max(lat_asc, dev_asc) if use_hi else lat_asc
    for i, ln in enumerate(lines):
        by = top_y + i * line_h + asc
        if shadow_rgba is not None:
            _draw_mixed_line(draw, x + shadow_offset[0], by + shadow_offset[1], ln, lat_f, dev_f, shadow_rgba)
        _draw_mixed_line(draw, x, by, ln, lat_f, dev_f, fill)

# ---------------- Option 1: Motion Graphics & Layout Helpers ----------------

def cover_crop_resize(img, target_w, target_h, margin=POLLINATIONS_CROP_MARGIN):
    rgb = img.convert("RGB")
    w, h = rgb.size
    if margin > 0:
        dx, dy = int(w * margin), int(h * margin)
        if w - 2 * dx > 40 and h - 2 * dy > 40:
            rgb = rgb.crop((dx, dy, w - dx, h - dy))
            w, h = rgb.size
    target_ratio, cur_ratio = target_w / target_h, w / h
    if cur_ratio > target_ratio:
        new_w = int(h * target_ratio)
        left = (w - new_w) // 2
        rgb = rgb.crop((left, 0, left + new_w, h))
    else:
        new_h = int(w / target_ratio)
        top = (h - new_h) // 2
        rgb = rgb.crop((0, top, w, top + new_h))
    return rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)

def create_mesh_gradient(w, h, palette, variant=0):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xn, yn = xx / max(w - 1, 1), yy / max(h - 1, 1)
    c1 = np.array(palette["bg1"], dtype=np.float32)
    c2 = np.array(palette["bg2"], dtype=np.float32)
    ac = np.array(palette["accent"], dtype=np.float32)
    ac2 = np.array(palette["accent2"], dtype=np.float32)

    mix = np.clip(0.55 * xn + 0.45 * yn if variant % 2 == 0 else 0.65 * (1 - xn) + 0.35 * yn, 0.0, 1.0)
    rgb = c1[None, None, :] * (1 - mix[:, :, None]) + c2[None, None, :] * mix[:, :, None]
    orb_sets = [((0.82, 0.24), (0.18, 0.80)), ((0.20, 0.26), (0.85, 0.78)), ((0.76, 0.72), (0.24, 0.22))]
    for idx, (cx, cy) in enumerate(orb_sets[variant % 3]):
        dist2 = ((xn - cx) / 0.42) ** 2 + ((yn - cy) / 0.56) ** 2
        glow = np.exp(-dist2 * 1.45) * (0.26 if idx == 0 else 0.16)
        rgb += glow[:, :, None] * (ac if idx == 0 else ac2)[None, None, :]

    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    step = max(56, w // 26)
    for y in range(step // 2, h, step):
        for x in range(step // 2, w, step):
            od.ellipse((x - 1, y - 1, x + 2, y + 2), fill=(*palette["accent"], 28))
    for offset in range(-h, w + h, max(160, w // 9)):
        od.line([(offset, 0), (offset - h // 2, h)], fill=(*palette["accent"], 20), width=2)
    return Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")

def prepare_ai_bg(image_path, w, h, palette, darken=0.45, left_scrim=True):
    with Image.open(image_path) as im:
        base = cover_crop_resize(im, w, h, margin=POLLINATIONS_CROP_MARGIN)
    base = ImageEnhance.Contrast(ImageEnhance.Color(base).enhance(1.14)).enhance(1.08)
    base = base.filter(ImageFilter.GaussianBlur(radius=0.8))
    arr = np.asarray(base, dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xn, yn = xx / max(w - 1, 1), yy / max(h - 1, 1)
    bg1 = np.array(palette["bg1"], dtype=np.float32)
    arr = arr * (1 - darken) + bg1[None, None, :] * darken
    if left_scrim:
        scrim = np.clip(1.0 - xn * 1.18, 0.0, 1.0) ** 1.25 * 0.74
        arr = arr * (1 - scrim[:, :, None]) + bg1[None, None, :] * scrim[:, :, None]
    edge_v = np.clip(((xn - 0.5) * 1.9) ** 2 + ((yn - 0.5) * 1.9) ** 2 - 0.35, 0.0, 1.0) * 0.36
    arr = arr * (1 - edge_v[:, :, None])
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")

def draw_rounded_card(draw, box, radius, fill_rgba, outline_rgba=None, width=2):
    draw.rounded_rectangle(box, radius=radius, fill=fill_rgba, outline=outline_rgba, width=width)

def draw_mini_infographic(img_rgba, box, palette, seed_idx=0):
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    d = ImageDraw.Draw(img_rgba)
    draw_rounded_card(d, box, 26, (*palette["panel"], 220), (*palette["accent"], 120), width=3)
    ac, ac2 = palette["accent"], palette["accent2"]
    mode = seed_idx % 3
    if mode == 0:
        bars = [0.28, 0.42, 0.36, 0.62, 0.78, 0.92]
        pad_x, base_y, top_y = int(w * 0.12), y2 - int(h * 0.18), y1 + int(h * 0.22)
        bw = (w - 2 * pad_x) // (len(bars) * 2 - 1)
        for i, val in enumerate(bars):
            bx1 = x1 + pad_x + i * (bw * 2)
            by1 = int(base_y - (base_y - top_y) * val)
            d.rounded_rectangle((bx1, by1, bx1 + bw, base_y), radius=8,
                                fill=(*ac, 235) if i >= len(bars) - 2 else (*ac2, 165))
        d.line([(x1 + pad_x - 10, base_y), (x2 - pad_x + 10, base_y)], fill=(255, 255, 255, 90), width=3)
    elif mode == 1:
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        for r_frac, alpha in [(0.36, 55), (0.28, 95), (0.20, 150)]:
            r = int(min(w, h) * r_frac)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*ac, alpha), width=5)
        ra = int(min(w, h) * 0.28)
        d.arc((cx - ra, cy - ra, cx + ra, cy + ra), start=-90, end=195, fill=(*ac, 255), width=12)
        ri = int(min(w, h) * 0.10)
        d.ellipse((cx - ri, cy - ri, cx + ri, cy + ri), fill=(*ac, 220))
    else:
        px0, py0 = int(w * 0.12), int(h * 0.22)
        pts = [(x1 + px0, y2 - py0), (x1 + int(w * 0.30), y2 - int(h * 0.36)),
               (x1 + int(w * 0.48), y2 - int(h * 0.44)), (x1 + int(w * 0.66), y2 - int(h * 0.64)),
               (x2 - px0, y1 + py0)]
        for gy in range(y1 + py0, y2 - py0 + 1, max(40, h // 5)):
            d.line([(x1 + px0, gy), (x2 - px0, gy)], fill=(255, 255, 255, 30), width=2)
        d.line(pts, fill=(*ac, 240), width=7, joint="curve")
        for i, (px, py) in enumerate(pts):
            rr = 14 if i == len(pts) - 1 else 9
            d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(*ac, 255), outline=(10, 15, 30, 255), width=3)

def extract_stat_badge(text):
    patterns = [
        r"[₹$]\d[\d,]*(?:\.\d+)?[KMBkmbLlCc]?",
        r"\d+(?:\.\d+)?%",
        r"\b\d{1,3}[xX]\b",
        r"\b\d+\s+(?:years?|months?|days?|hours?|minutes?|steps?|rules?|ways?|tools?|tips?)\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m and len(m.group(0).strip()) <= 12:
            return m.group(0).strip().upper()
    return None

def create_thumbnail(thumb_text, badge_display, palette, ai_image_path=None, output_path="thumbnail.jpg"):
    has_ai = bool(ai_image_path and os.path.exists(ai_image_path))
    bg = prepare_ai_bg(ai_image_path, VIDEO_W, VIDEO_H, palette, darken=0.22, left_scrim=True) if has_ai else create_mesh_gradient(VIDEO_W, VIDEO_H, palette, variant=0)
    canvas = bg.convert("RGBA")
    d = ImageDraw.Draw(canvas)
    d.rectangle([(18, 18), (VIDEO_W - 18, VIDEO_H - 18)], outline=(*palette["accent"], 230), width=10)
    if not has_ai:
        draw_mini_infographic(canvas, (760, 150, 1190, 560), palette, seed_idx=2)

    lat_b, dev_b = _load_font_pair(30, bold=True)
    pill_tw = _measure_mixed_line(d, badge_display, lat_b, dev_b)
    draw_rounded_card(d, (68, 66, int(68 + pill_tw + 56), 128), 31, (*palette["accent"], 255))
    _draw_mixed_pill_text(d, 96, 78, badge_display, 30, (10, 15, 28, 255), bold=True)

    headline = thumb_text.strip()
    if not _has_devanagari(headline):
        headline = headline.upper()
    max_tw = 680 if has_ai else 640
    lat_f, dev_f, lines, line_h, sz, mw, th = fit_mixed_block(d, headline, max_tw, 410, start_size=102, min_size=54, bold=True)
    y_text = max(175, 395 - th // 2)
    draw_mixed_block(d, 68, y_text, lines, lat_f, dev_f, line_h, sz, (255, 255, 255, 255),
                     shadow_rgba=(0, 0, 0, 195), shadow_offset=(6, 8))
    bar_y = min(635, y_text + th + 28)
    d.rounded_rectangle((68, bar_y, 290, bar_y + 12), radius=6, fill=(*palette["accent"], 255))
    canvas.convert("RGB").save(output_path, quality=95)
    return output_path

def split_long_scenes(script):
    sents = _split_sentences(script)
    if not sents:
        return [_clean_tts_text(script)]
    group_size = 2
    while math.ceil(len(sents) / group_size) > MAX_SCENES:
        group_size += 1
    return [" ".join(sents[i:i + group_size]).strip() for i in range(0, len(sents), group_size) if sents[i:i + group_size]]

def render_long_scene_assets(idx, total, title, chunk, badge_display, lang, palette, ai_images, scene_dir):
    labels = UI_LABELS.get(lang, UI_LABELS["en"])
    has_ai = len(ai_images) > 0
    layouts = ["hero", "split", "spotlight"] if has_ai else ["spotlight", "split"]
    layout = layouts[idx % len(layouts)]
    ai_img = ai_images[idx % len(ai_images)] if has_ai else None

    bg_path = os.path.join(scene_dir, f"bg_{idx:03d}.png")
    ov_path = os.path.join(scene_dir, f"ov_{idx:03d}.png")
    bg = prepare_ai_bg(ai_img, BG_W, BG_H, palette, darken=0.45, left_scrim=True) if (layout == "hero" and ai_img) else create_mesh_gradient(BG_W, BG_H, palette, variant=idx)
    bg.save(bg_path, quality=92)

    ov = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    lat_b, dev_b = _load_font_pair(22, bold=True)
    pill_tw = _measure_mixed_line(d, badge_display, lat_b, dev_b)
    draw_rounded_card(d, (48, 34, int(48 + pill_tw + 40), 78), 22, (*palette["accent"], 240))
    _draw_mixed_pill_text(d, 68, 44, badge_display, 22, (10, 15, 28, 255), bold=True)

    short_title = title[:46] + ("..." if len(title) > 46 else "")
    lat_t, dev_t = _load_font_pair(22, bold=False)
    tw_top = _measure_mixed_line(d, short_title, lat_t, dev_t)
    _draw_mixed_pill_text(d, VIDEO_W - 48 - tw_top, 44, short_title, 22, (226, 232, 240, 210), bold=False)

    stat = extract_stat_badge(chunk)
    num_lbl = f"{idx + 1:02d}"
    if layout == "hero":
        draw_rounded_card(d, (48, 336, 870, 672), 26, (*palette["panel"], 214), (*palette["accent"], 130), width=3)
        d.rounded_rectangle((48, 366, 58, 642), radius=5, fill=(*palette["accent"], 255))
        if stat:
            lat_s, dev_s = _load_font_pair(25, bold=True)
            sw = _measure_mixed_line(d, stat, lat_s, dev_s) + 36
            draw_rounded_card(d, (88, 364, int(88 + sw), 412), 24, (*palette["accent"], 255))
            _draw_mixed_pill_text(d, 106, 374, stat, 25, (10, 15, 28, 255), bold=True)
            y0, mh = 428, 216
        else:
            hdr = f"{labels['key_takeaway']}  •  {idx + 1:02d}/{total:02d}"
            _draw_mixed_pill_text(d, 88, 366, hdr, 22, (*palette["accent"], 235), bold=True)
            y0, mh = 410, 234
        lat_f, dev_f, lines, line_h, sz, mw, th = fit_mixed_block(d, chunk, 740, mh, start_size=34, min_size=22, bold=True)
        draw_mixed_block(d, 88, y0 + max(0, (mh - th) // 2), lines, lat_f, dev_f, line_h, sz, (248, 250, 252, 255))
    elif layout == "split":
        draw_rounded_card(d, (48, 130, 672, 650), 28, (*palette["panel"], 220), (255, 255, 255, 36), width=2)
        d.rounded_rectangle((78, 166, 150, 174), radius=4, fill=(*palette["accent"], 255))
        hdr = f"{labels['highlight']}: {stat}" if stat else f"{labels['section']} {num_lbl} {labels['of']} {total:02d}"
        _draw_mixed_pill_text(d, 78, 186, hdr, 24, (*palette["accent"], 250), bold=True)
        lat_f, dev_f, lines, line_h, sz, mw, th = fit_mixed_block(d, chunk, 548, 375, start_size=34, min_size=22, bold=False)
        draw_mixed_block(d, 78, 240 + max(0, (375 - th) // 2), lines, lat_f, dev_f, line_h, sz, (241, 245, 249, 255))
        rbox = (712, 130, 1232, 650)
        if ai_img:
            with Image.open(ai_img) as im:
                framed = cover_crop_resize(im, rbox[2] - rbox[0], rbox[3] - rbox[1], margin=POLLINATIONS_CROP_MARGIN)
            framed = ImageEnhance.Color(framed).enhance(1.12)
            mask = Image.new("L", framed.size, 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, framed.width, framed.height), radius=26, fill=255)
            ov.paste(framed, (rbox[0], rbox[1]), mask)
            d.rounded_rectangle(rbox, radius=26, outline=(*palette["accent"], 190), width=4)
        else:
            draw_mini_infographic(ov, rbox, palette, seed_idx=idx)
    else:
        cx, cy = 225, 390
        for r, a, wd in [(136, 45, 4), (112, 95, 5), (92, 195, 7)]:
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*palette["accent"], a), width=wd)
        d.ellipse((cx - 82, cy - 82, cx + 82, cy + 82), fill=(*palette["panel"], 235))
        anchor = stat if (stat and len(stat) <= 8) else num_lbl
        asz = 42 if len(anchor) >= 5 else 68
        _draw_mixed_pill_text(d, 0, cy - int(asz * 0.52), anchor, asz, (255, 255, 255, 255), bold=True, align_center_x=cx)
        sub = labels["key_stat"] if anchor == stat else f"{labels['step']} {idx + 1}"
        _draw_mixed_pill_text(d, 0, cy + 156, sub, 22, (*palette["accent"], 240), bold=True, align_center_x=cx)
        draw_rounded_card(d, (410, 155, 1232, 625), 28, (*palette["panel"], 220), (*palette["accent"], 100), width=3)
        lat_f, dev_f, lines, line_h, sz, mw, th = fit_mixed_block(d, chunk, 730, 385, start_size=36, min_size=23, bold=True)
        draw_mixed_block(d, 456, 198 + max(0, (385 - th) // 2), lines, lat_f, dev_f, line_h, sz, (248, 250, 252, 255))

    ov.save(ov_path)
    return bg_path, ov_path

def build_zoompan_expr(cam_idx, frames):
    denom = max(frames - 1, 1)
    mode = cam_idx % 4
    if mode == 0:
        return f"zoompan=z='1+0.12*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS}"
    if mode == 1:
        return f"zoompan=z='1.12-0.12*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS}"
    if mode == 2:
        return f"zoompan=z='1.10':x='(iw-iw/zoom)*(on/{denom})':y='ih/2-(ih/zoom/2)':d={frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS}"
    return f"zoompan=z='1.10':x='(iw-iw/zoom)*(1-on/{denom})':y='ih/2-(ih/zoom/2)':d={frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS}"

def render_long_video_ffmpeg(title, script, badge_display, lang, palette, ai_images, audio_path, output_path="final_video.mp4"):
    chunks = split_long_scenes(script)
    total_dur = get_audio_duration(audio_path)
    total_chars = sum(max(len(c), 1) for c in chunks)
    scene_dir = "scenes_long"
    os.makedirs(scene_dir, exist_ok=True)
    temp_files, clip_paths, offset = [], [], 0.0
    try:
        for i, chunk in enumerate(chunks):
            dur = max(0.5, total_dur - offset) if i == len(chunks) - 1 else total_dur * (max(len(chunk), 1) / total_chars)
            frames = max(12, int(round(dur * FPS)))
            bg_path, ov_path = render_long_scene_assets(i, len(chunks), title, chunk, badge_display, lang, palette, ai_images, scene_dir)
            clip_path = os.path.join(scene_dir, f"clip_{i:03d}.mp4")
            temp_files.extend([bg_path, ov_path, clip_path])

            zp = build_zoompan_expr(i, frames)
            bar_x = f"-{VIDEO_W}+{VIDEO_W}*min(1,(t+{offset:.3f})/{max(total_dur, 0.1):.3f})"
            fc = (
                f"[0:v]{zp},fade=t=in:st=0:d=0.25,format=yuv420p[bg];"
                f"[1:v]format=rgba,fade=t=in:st=0:d=0.35:alpha=1[ov];"
                f"color=c={palette['hex']}:s={VIDEO_W}x10:r={FPS}:d={dur + 0.5:.3f}[bar];"
                f"[bg][ov]overlay=x=0:y='if(lt(t,0.38),36*(1-t/0.38)*(1-t/0.38),0)':eval=frame:format=auto:shortest=1[v1];"
                f"[v1]drawbox=x=0:y={VIDEO_H-10}:w={VIDEO_W}:h=10:color=0x0f172a@0.72:t=fill[v2];"
                f"[v2][bar]overlay=x='{bar_x}':y={VIDEO_H-10}:eval=frame:format=auto:shortest=1,format=yuv420p[vout]"
            )
            cmd = [
                "ffmpeg", "-y",
                "-i", bg_path,
                "-framerate", str(FPS), "-loop", "1", "-t", f"{dur + 0.5:.3f}", "-i", ov_path,
                "-filter_complex", fc, "-map", "[vout]", "-t", f"{dur:.3f}",
                "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-pix_fmt", "yuv420p", "-an", clip_path
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            clip_paths.append(clip_path)
            offset += dur
            if (i + 1) % 10 == 0 or i == len(chunks) - 1:
                print(f"Rendered long scene {i + 1}/{len(chunks)} ({offset:.1f}s/{total_dur:.1f}s)")

        concat_txt = os.path.join(scene_dir, "concat.txt")
        temp_files.append(concat_txt)
        with open(concat_txt, "w", encoding="utf-8") as f:
            for p in clip_paths:
                safe_p = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{safe_p}'\n")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt,
             "-i", audio_path, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
             "-movflags", "+faststart", "-shortest", output_path],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        return output_path, total_dur
    finally:
        _cleanup_files(temp_files)
        try:
            os.rmdir(scene_dir)
        except OSError:
            pass

# ---------------- YouTube Upload ----------------

def build_youtube_client():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"]
    )
    return build("youtube", "v3", credentials=creds)

def _is_upload_limit_error(err):
    chunks = [str(err)]
    content = getattr(err, "content", None)
    if content:
        chunks.append(content.decode("utf-8", errors="ignore") if isinstance(content, (bytes, bytearray)) else str(content))
    details = getattr(err, "error_details", None)
    if details:
        chunks.append(str(details))
    reason = getattr(err, "reason", None)
    if reason:
        chunks.append(str(reason))
    blob = " ".join(chunks).lower()
    return ("uploadlimitexceeded" in blob) or ("exceeded the number of videos they may upload" in blob)

def upload_video(youtube, video_path, title, description, tags, lang="en", thumb_path=None):
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags,
            "categoryId": "28",
            "defaultLanguage": lang,
            "defaultAudioLanguage": lang,
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    try:
        response = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    except Exception as e:
        if _is_upload_limit_error(e):
            print(
                "YouTube daily upload limit reached (uploadLimitExceeded). "
                "Exiting cleanly with status 0; history unchanged so the next run retries this same language."
            )
            return None
        raise
    video_id = response["id"]
    print(f"Uploaded Video ID ({lang.upper()}): {video_id}")
    if thumb_path:
        youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(thumb_path)).execute()
        print("Custom thumbnail uploaded successfully.")
    return video_id

if __name__ == "__main__":
    used_topics = load_used_topics()
    lang = choose_next_language(used_topics)
    print(f"Selected language for this long video (history count={len(used_topics)}): {'HINDI' if lang == 'hi' else 'ENGLISH'} ({lang})")
    if lang == "hi":
        check_hindi_font_support()

    palette = random.choice(PALETTES)
    meta = generate_script_and_metadata(used_topics, lang=lang)
    youtube = build_youtube_client()

    if UPLOAD_LONG_VIDEO and meta.get("script"):
        ai_images = []
        thumb_file = None
        video_file = None
        try:
            meta = expand_script_before_tts(meta, lang=lang)
            print(f"Pre-TTS script length ({lang.upper()}): {len(meta['script'].split())} words.")

            fetcher = PollinationsFetcher(enabled=ENABLE_POLLINATIONS, max_images=POLLINATIONS_MAX_IMAGES)
            visual_prompts = prepare_visual_prompts(meta)

            hero_img = fetcher.fetch_image(visual_prompts[0], "ai_long_0.jpg", width=768, height=432)
            if hero_img:
                ai_images.append(hero_img)

            asyncio.run(generate_voiceover(meta["script"], output_path="voice.mp3", lang=lang))
            final_audio_dur = asyncio.run(ensure_min_audio_duration(meta, audio_path="voice.mp3", lang=lang))
            print(f"Final audio duration ({lang.upper()}): {final_audio_dur:.1f}s ({final_audio_dur / 60:.2f} min).")

            for i in range(1, len(visual_prompts)):
                if fetcher.disabled_reason:
                    break
                extra = fetcher.fetch_image(visual_prompts[i], f"ai_long_{i}.jpg", width=768, height=432)
                if extra:
                    ai_images.append(extra)

            print(f"Using {len(ai_images)} Pollinations AI image(s) + Option 1 motion graphics ({lang.upper()}).")
            thumb_file = create_thumbnail(meta["thumb_text"], meta["badge_display"], palette,
                                          ai_image_path=ai_images[0] if ai_images else None)
            video_file, long_dur = render_long_video_ffmpeg(
                meta["title"], meta["script"], meta["badge_display"], lang, palette, ai_images, "voice.mp3"
            )
            print(f"Long video rendered ({long_dur:.1f}s, {lang.upper()}).")
            video_id = upload_video(
                youtube, video_file, meta["title"], meta["description"], meta["tags"], lang=lang, thumb_path=thumb_file
            )
            if video_id:
                save_used_topic(meta["title"])
                print(f"Saved '{meta['title']}' to {HISTORY_FILE}")
            else:
                print("Skipped saving to history due to uploadLimitExceeded; will retry on next scheduled run.")
        finally:
            _cleanup_files(ai_images + [thumb_file, video_file])
