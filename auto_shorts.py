# auto_shorts.py - 15-30s YouTube Shorts: EN/HI + uploadLimitExceeded Safe Exit + Kinetic Captions + AI + Trends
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

SHORTS_HISTORY_FILE = "used_shorts.json"
LONG_HISTORY_FILE = "used_topics.json"

# Alternating language schedule (uses len(used_shorts) % len(ALTERNATE_LANGUAGES))
# ["en", "hi"] -> English, Hindi, English, Hindi...
# (Change to ["en", "en", "hi"] for 2 English Shorts per 1 Hindi Short)
ALTERNATE_LANGUAGES = ["en", "hi"]

SHORT_MIN_SECONDS = 15.0
SHORT_MAX_SECONDS = 29.5

# Live trend settings (uses optional YT_API_KEY secret; falls back to evergreen if unset)
USE_TRENDS_RATIO = 0.75   # 75% trending angles, 25% evergreen topics
TREND_LOOKBACK_DAYS = 7   # Look at top-viewed Shorts/short videos published in the last 7 days

# Option 3: Free Pollinations Classic AI vertical image (no API key required)
ENABLE_POLLINATIONS = True
POLLINATIONS_MAX_IMAGES = 1         # 1 vertical hero image keeps Shorts fast & avoids 402 hits
POLLINATIONS_COOLDOWN_SECONDS = 48  # Respect 1 image per 45s per IP Classic limit
POLLINATIONS_TIMEOUT_SECONDS = 55
POLLINATIONS_CROP_MARGIN = 0.07     # Trim 7% outer margin to drop any corner logo badge

# Vertical Shorts rendering (FFmpeg-powered for smooth kinetic animation & fast renders)
SHORT_W, SHORT_H = 1080, 1920
BG_W, BG_H = 1350, 2400             # 1.25x supersampled canvas for smooth zoompan
FPS = 24
SAFE_X_LEFT = 76
SAFE_X_RIGHT = 918                  # Keeps text clear of right-side Like/Comment/Share icons

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation hacks, and prompt engineering shortcuts that save time or make money"),
    ("FINANCE", "Quick personal finance rules, credit score secrets, tax tips, and money mistakes to avoid"),
    ("INVESTING", "Index funds, compounding math, dividend basics, and costly beginner investing traps"),
    ("BUSINESS", "Zero-cost side hustles, digital product ideas, and practical online income tactics"),
    ("PRODUCTIVITY", "High-income skills, career moves, and sharp daily focus or time-management systems")
]

BADGE_HI = {
    "AI & TECH": "AI और टेक",
    "FINANCE": "फाइनेंस",
    "INVESTING": "निवेश",
    "BUSINESS": "बिजनेस",
    "PRODUCTIVITY": "प्रोडक्टिविटी",
}

CTA_BY_LANG = {
    "en": "Follow for daily tips",
    "hi": "रोज़ाना टिप्स के लिए फॉलो करें",
}

TRENDING_QUERIES_EN = {
    "AI & TECH": ["free AI tools", "AI tips tricks", "AI automation", "ChatGPT Gemini hacks"],
    "FINANCE": ["money saving tips", "personal finance rules", "credit score hacks", "tax tips"],
    "INVESTING": ["investing tips", "index funds", "dividend investing", "investing mistakes"],
    "BUSINESS": ["AI side hustle", "side hustle ideas", "passive income tips", "online business"],
    "PRODUCTIVITY": ["productivity hacks", "time management tips", "high income skills", "study work smarter"]
}

TRENDING_QUERIES_HI = {
    "AI & TECH": ["AI tools hindi shorts", "ChatGPT tricks hindi", "AI hacks hindi", "free AI app hindi"],
    "FINANCE": ["money saving tips hindi", "personal finance hindi", "credit score hindi", "tax tips hindi"],
    "INVESTING": ["share market tips hindi", "SIP investing hindi", "stock market hindi", "investing mistakes hindi"],
    "BUSINESS": ["side hustle hindi", "online income hindi", "AI business hindi", "passive income hindi"],
    "PRODUCTIVITY": ["productivity tips hindi", "time management hindi", "focus study tips hindi", "high income skills hindi"]
}

DEFAULT_VERTICAL_THEMES = {
    "AI & TECH": "vertical dark futuristic neon neural network glowing cyan glass smartphone desk cinematic lighting no text",
    "FINANCE": "vertical moody dark luxury glass skyscraper skyline emerald glow night bokeh dramatic photography no text",
    "INVESTING": "vertical glowing golden upward light waves dark obsidian minimalist studio render dramatic depth no text",
    "BUSINESS": "vertical sleek minimalist home studio desk laptop warm amber lamp evening moody photography no text",
    "PRODUCTIVITY": "vertical calm minimalist dark workspace sleek clock coffee sunlight beam architectural photo no text"
}

VOICE_FALLBACKS_BY_LANG = {
    "en": ["en-US-AndrewNeural", "en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-BrianNeural"],
    "hi": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"],
}
VOICE_RATE_BY_LANG = {"en": "+4%", "hi": "+6%"}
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

def load_json_list(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                return data if isinstance(data, list) else []
            except json.JSONDecodeError:
                return []
    return []

def save_used_short(title):
    topics = load_json_list(SHORTS_HISTORY_FILE)
    topics.append(title)
    with open(SHORTS_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, indent=2, ensure_ascii=False)

def choose_next_language(used_shorts):
    if not ALTERNATE_LANGUAGES:
        return "en"
    return ALTERNATE_LANGUAGES[len(used_shorts) % len(ALTERNATE_LANGUAGES)]

def is_too_similar(candidate, used_titles):
    stop = {
        "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
        "from", "into", "free", "best", "top", "new", "tips", "shorts", "you", "can",
        "के", "का", "की", "में", "है", "हैं", "से", "को", "और", "पर", "यह", "वह",
        "कैसे", "क्या", "क्यों", "एक", "भी", "करें", "लिए", "हो", "hindi", "mein",
    }
    tok_re = r"[\u0900-\u097f]+|[a-z0-9]+"
    cand_words = set(re.findall(tok_re, candidate.lower())) - stop
    if not cand_words:
        return False
    for old in used_titles[-130:]:
        old_words = set(re.findall(tok_re, old.lower())) - stop
        if not old_words:
            continue
        if len(cand_words & old_words) / min(len(cand_words), len(old_words)) >= 0.7:
            return True
    return False

def fetch_trending_titles(badge, used_titles, lang="en", video_duration="short"):
    api_key = os.environ.get("YT_API_KEY", "").strip()
    if not api_key:
        print("YT_API_KEY not found - falling back to evergreen Short topic.")
        return [], None
    if random.random() > USE_TRENDS_RATIO:
        print("Scheduled evergreen Short run (mixing evergreen with trends).")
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
        print(f"Found {len(top)} live {lang.upper()} trending Short references for '{query}' ({badge}).")
        return top, query
    except Exception as e:
        print(f"Trend lookup skipped ({e}) - falling back to evergreen.")
        return [], query

def pick_target_length(lang="en"):
    target_seconds = random.randint(int(SHORT_MIN_SECONDS), 29)
    if lang == "hi":
        min_words = max(34, round(target_seconds * 2.10))
        max_words = min(68, max(min_words + 5, round(target_seconds * 2.38)))
    else:
        min_words = max(38, round(target_seconds * 2.30))
        max_words = min(75, max(min_words + 5, round(target_seconds * 2.55)))
    return target_seconds, min_words, max_words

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

def generate_short_metadata(used_shorts, used_long_topics, target_seconds, min_words, max_words, lang="en"):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_combined = used_shorts[-100:] + used_long_topics[-30:]
    avoid_list = "\n".join(f"- {t}" for t in avoid_combined) if avoid_combined else "None yet."
    trend_lines, trend_query = fetch_trending_titles(badge, avoid_combined, lang=lang, video_duration="short")

    if trend_lines:
        trend_block = (
            f"LIVE YOUTUBE TRENDING SHORTS/SHORT VIDEOS (past {TREND_LOOKBACK_DAYS} days for '{trend_query}'):\n"
            + "\n".join(trend_lines)
            + "\n\nPick ONE high-curiosity theme or takeaway inspired by these top-viewed videos and craft a completely ORIGINAL, "
            "punchy YouTube Short angle. Do NOT copy any title word-for-word and do NOT invent unverified breaking news, prices, or dates."
        )
    else:
        trend_block = f"Invent a completely NEW, sharp, curiosity-driven evergreen YouTube Short topic in this category: {category_desc}."

    if lang == "hi":
        lang_rules = (
            "LANGUAGE: Write 'short_title', 'short_script', and 'description' in natural, punchy conversational HINDI "
            "using Devanagari script, as spoken by popular Indian Shorts creators. Keep short familiar acronyms like AI, SIP, EMI, UPI, ChatGPT "
            "and ₹/number formats naturally where appropriate. End sentences with । or ? or !. "
            "Keep 'image_prompt' STRICTLY in ENGLISH for best image quality."
        )
        title_spec = "punchy Hindi curiosity-hook title in Devanagari under 55 characters (do not include #Shorts)"
        script_spec = f"natural punchy spoken Hindi script (Devanagari script) targeting about {target_seconds} seconds aloud (aim for {min_words} to {max_words} words, strictly 34 to 68 words total so the Short runs 15 to 30 seconds). Use 3 to 6 short spoken sentences: bold scroll-stopping hook, 1 concrete insight/₹ figure, quick subscribe CTA. End sentences with । or ? or !. No stage directions, no markdown, no bullet symbols."
        desc_spec = "2-line Hindi Short description in Devanagari summarizing the takeaway, plus 4 relevant hashtags"
        tags_spec = "list of 8 high-search-volume Hindi and Hinglish tags"
    else:
        lang_rules = "LANGUAGE: Write in clear, punchy global English targeting US/UK/Canada/India."
        title_spec = "punchy curiosity-hook title under 55 characters (do not include #Shorts)"
        script_spec = f"a natural, punchy plain-text spoken script targeting about {target_seconds} seconds aloud (aim for {min_words} to {max_words} words, staying strictly within 38 to 75 words total so the Short runs flexibly between 15 and 30 seconds based on the idea). Use 3 to 6 short spoken sentences. Sentence 1 must be a bold scroll-stopping hook. Middle sentences deliver one concrete, actionable insight, example, or number. Final sentence is a quick subscribe call to action. No stage directions, no markdown, no bullet symbols."
        desc_spec = "2-line YouTube Short description summarizing the takeaway, plus 4 relevant hashtags"
        tags_spec = "list of 8 relevant high-search-volume tags"

    prompt = f"""
    {trend_block}
    (Randomness seed: {seed})

    {lang_rules}

    STRICT RULE - Do NOT repeat, reword, or closely overlap with any of these previously published titles:
    {avoid_list}

    Return ONLY valid JSON with these exact keys:
    - "short_title": {title_spec}
    - "image_prompt": 1 concise cinematic vertical 9:16 background image prompt written strictly in ENGLISH (12 to 18 words). Describe moody dark-lit objects, skyline, tech workspace, or abstract lighting with clean center space for captions. STRICTLY NO text, NO words, NO letters, NO numbers, NO watermark, NO logo.
    - "short_script": {script_spec}
    - "description": {desc_spec}
    - "tags": {tags_spec}
    """
    data = generate_json_with_fallback(
        client, prompt,
        required_keys=("short_title", "short_script", "description", "tags"),
        non_empty_key="short_script"
    )
    data["badge"] = badge
    data["badge_display"] = BADGE_HI[badge] if lang == "hi" else badge
    data["lang"] = lang
    return data

# ---------------- Option 3: Pollinations Classic Free AI Vertical Image ----------------

class PollinationsFetcher:
    def __init__(self, enabled=ENABLE_POLLINATIONS, max_images=POLLINATIONS_MAX_IMAGES):
        self.enabled = enabled
        self.max_images = max_images
        self.last_call_ts = 0.0
        self.disabled_reason = None
        self.fetched_count = 0

    def fetch_image(self, prompt, out_path, width=432, height=768):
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
            clean_prompt += ", cinematic moody lighting, vertical composition, no text, no watermark"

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
            print(f"Fetched Pollinations vertical AI image #{self.fetched_count}: {out_path} ({len(raw) // 1024} KB)")
            return out_path
        except urllib.error.HTTPError as e:
            if e.code == 402:
                self.disabled_reason = "HTTP 402 Payment Required"
                print("Pollinations Classic returned HTTP 402; using Option 1 animated graphics.")
            else:
                print(f"Pollinations HTTP {e.code} ({e.reason}); using Option 1 animated graphics.")
            return None
        except Exception as e:
            print(f"Pollinations fetch skipped ({e}); using Option 1 animated graphics.")
            return None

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

async def generate_voiceover(text, output_path="short_voice.mp3", lang="en", rate=None):
    chunks = _split_tts_chunks(text, max_chars=TTS_CHUNK_MAX_CHARS)
    if not chunks:
        raise ValueError("Cannot generate voiceover from empty script text.")
    voices = VOICE_FALLBACKS_BY_LANG.get(lang, VOICE_FALLBACKS_BY_LANG["en"])
    use_rate = rate or VOICE_RATE_BY_LANG.get(lang, "+4%")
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

def fit_audio_duration(audio_path, min_seconds=SHORT_MIN_SECONDS, max_seconds=SHORT_MAX_SECONDS, out_path="short_voice_fit.mp3"):
    raw_duration = get_audio_duration(audio_path)
    if min_seconds <= raw_duration <= max_seconds:
        return audio_path, raw_duration
    if raw_duration > max_seconds:
        ratio = raw_duration / max_seconds
        if ratio <= 1.45:
            subprocess.run(
                ["ffmpeg", "-y", "-i", audio_path, "-filter:a", f"atempo={ratio:.3f}", out_path],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return out_path, get_audio_duration(out_path)
        subprocess.run(
            ["ffmpeg", "-y", "-i", audio_path, "-filter:a", "atempo=1.45", "-t", str(max_seconds), out_path],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        return out_path, get_audio_duration(out_path)
    subprocess.run(
        ["ffmpeg", "-y", "-i", audio_path, "-filter:a", "apad", "-t", str(min_seconds), out_path],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    return out_path, raw_duration

# ---------------- Mixed Latin + Devanagari Typography (HarfBuzz/raqm) ----------------

def _load_font_pair(size, bold=True):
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

def _draw_mixed_pill_text(draw, x, y, text, size, fill, bold=True):
    lat_f, dev_f = _load_font_pair(size, bold=bold)
    w = _measure_mixed_line(draw, text, lat_f, dev_f)
    lat_asc, _ = lat_f.getmetrics() if hasattr(lat_f, "getmetrics") else (size, 0)
    dev_asc, _ = dev_f.getmetrics() if hasattr(dev_f, "getmetrics") else (size, 0)
    asc = max(lat_asc, dev_asc) if _has_devanagari(text) else lat_asc
    _draw_mixed_line(draw, x, y + asc, text, lat_f, dev_f, fill)
    return w

# ---------------- Option 1: Vertical Kinetic Captions & Multi-Shot Motion ----------------

def cover_crop_resize(img, target_w, target_h, margin=POLLINATIONS_CROP_MARGIN, y_bias=0.5):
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
        top = int((h - new_h) * y_bias)
        rgb = rgb.crop((0, top, w, top + new_h))
    return rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)

def create_vertical_mesh_bg(palette, variant=0):
    w, h = BG_W, BG_H
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xn, yn = xx / max(w - 1, 1), yy / max(h - 1, 1)
    c1 = np.array(palette["bg1"], dtype=np.float32)
    c2 = np.array(palette["bg2"], dtype=np.float32)
    ac = np.array(palette["accent"], dtype=np.float32)
    ac2 = np.array(palette["accent2"], dtype=np.float32)
    mix = np.clip(0.35 * xn + 0.65 * yn if variant % 2 == 0 else 0.45 * (1 - xn) + 0.55 * yn, 0.0, 1.0)
    rgb = c1[None, None, :] * (1 - mix[:, :, None]) + c2[None, None, :] * mix[:, :, None]
    orb_sets = [((0.78, 0.22), (0.20, 0.72)), ((0.22, 0.30), (0.82, 0.66)), ((0.52, 0.45), (0.18, 0.85))]
    for idx, (cx, cy) in enumerate(orb_sets[variant % 3]):
        dist2 = ((xn - cx) / 0.52) ** 2 + ((yn - cy) / 0.34) ** 2
        glow = np.exp(-dist2 * 1.45) * (0.30 if idx == 0 else 0.18)
        rgb += glow[:, :, None] * (ac if idx == 0 else ac2)[None, None, :]
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    step = 78
    for y in range(step // 2, h, step):
        for x in range(step // 2, w, step):
            od.ellipse((x - 1, y - 1, x + 2, y + 2), fill=(*palette["accent"], 30))
    cx, cy = w // 2, int(h * 0.46)
    for r_val in (340 + (variant % 2) * 35, 520 + (variant % 3) * 28):
        od.ellipse((cx - r_val, cy - r_val, cx + r_val, cy + r_val), outline=(*palette["accent"], 32), width=3)
    return Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")

def prepare_vertical_ai_bg(image_path, palette, variant=0):
    y_bias = [0.50, 0.25, 0.72, 0.40][variant % 4]
    with Image.open(image_path) as im:
        base = cover_crop_resize(im, BG_W, BG_H, margin=POLLINATIONS_CROP_MARGIN, y_bias=y_bias)
    base = ImageEnhance.Contrast(ImageEnhance.Color(base).enhance(1.16)).enhance(1.10)
    base = base.filter(ImageFilter.GaussianBlur(radius=0.6))
    arr = np.asarray(base, dtype=np.float32)
    yy, xx = np.mgrid[0:BG_H, 0:BG_W].astype(np.float32)
    xn, yn = xx / max(BG_W - 1, 1), yy / max(BG_H - 1, 1)
    bg1 = np.array(palette["bg1"], dtype=np.float32)
    ac = np.array(palette["accent"], dtype=np.float32)
    arr = arr * 0.56 + bg1[None, None, :] * 0.44
    tint_cx = 0.25 if variant % 2 == 0 else 0.78
    tint_cy = 0.28 if variant % 3 == 0 else 0.62
    tint = np.exp(-(((xn - tint_cx) / 0.55) ** 2 + ((yn - tint_cy) / 0.42) ** 2) * 1.6) * 0.14
    arr += tint[:, :, None] * ac[None, None, :]
    band = np.exp(-((yn - 0.50) / 0.28) ** 2) * 0.34 + np.clip((yn - 0.66) / 0.34, 0.0, 1.0) * 0.55
    band = np.clip(band, 0.0, 0.80)
    arr = arr * (1 - band[:, :, None]) + bg1[None, None, :] * band[:, :, None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")

def split_kinetic_beats(script, min_words=3, max_words=5):
    sents = _split_sentences(script)
    beats = []
    for sent in sents:
        words = sent.split()
        if len(words) <= max_words:
            beats.append(sent)
            continue
        n_parts = math.ceil(len(words) / max_words)
        step = math.ceil(len(words) / n_parts)
        for i in range(0, len(words), step):
            part = " ".join(words[i:i + step]).strip()
            if part:
                beats.append(part)
    return beats if beats else [_clean_tts_text(script)]

def pick_highlight_index(words):
    for i, w in enumerate(words):
        if re.search(r"[₹$%\d]", w):
            return i
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "into", "your", "just",
        "will", "have", "more", "than", "over", "each", "they", "them", "when", "what",
        "के", "का", "की", "में", "है", "हैं", "से", "को", "और", "पर", "यह", "वह", "भी", "एक", "तो", "ही",
    }
    best_i, best_len = 0, -1
    for i, w in enumerate(words):
        stripped = re.sub(r"[^\u0900-\u097fa-zA-Z]", "", w)
        score = len(stripped) if stripped.lower() not in stop else 0
        if score > best_len:
            best_len = score
            best_i = i
    return best_i

def extract_stat_badge(text):
    patterns = [
        r"[₹$]\d[\d,]*(?:\.\d+)?[KMBkmbLlCc]?",
        r"\d+(?:\.\d+)?%",
        r"\b\d{1,3}[xX]\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m and len(m.group(0).strip()) <= 10:
            return m.group(0).strip().upper()
    return None

def draw_rounded_card(draw, box, radius, fill_rgba, outline_rgba=None, width=2):
    draw.rounded_rectangle(box, radius=radius, fill=fill_rgba, outline=outline_rgba, width=width)

def render_short_caption_png(text, badge_display, lang, palette, out_path, is_last=False):
    ov = Image.new("RGBA", (SHORT_W, SHORT_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    lat_b, dev_b = _load_font_pair(32, bold=True)
    pill_tw = _measure_mixed_line(d, badge_display, lat_b, dev_b)
    draw_rounded_card(d, (SAFE_X_LEFT, 250, int(SAFE_X_LEFT + pill_tw + 54), 318), 34, (*palette["accent"], 245))
    _draw_mixed_pill_text(d, SAFE_X_LEFT + 27, 265, badge_display, 32, (10, 15, 28, 255), bold=True)

    stat = extract_stat_badge(text)
    if stat:
        lat_s, dev_s = _load_font_pair(44, bold=True)
        sw = _measure_mixed_line(d, stat, lat_s, dev_s) + 56
        draw_rounded_card(d, (SAFE_X_LEFT, 594, int(SAFE_X_LEFT + sw), 680), 20, (*palette["panel"], 235), (*palette["accent"], 230), width=4)
        _draw_mixed_pill_text(d, SAFE_X_LEFT + 28, 610, stat, 44, (*palette["accent"], 255), bold=True)

    words = text.split()
    hi_idx = pick_highlight_index(words)
    is_hi = _has_devanagari(text)
    # Leave Devanagari un-uppercased; uppercase English beats for punch
    disp_words = [w if _has_devanagari(w) else w.upper() for w in words]
    max_line_w = SAFE_X_RIGHT - SAFE_X_LEFT - 36
    line_mult = 1.50 if is_hi else 1.32

    chosen_pair, lines, line_h, chosen_size = None, [], 0, 50
    for fsize in (80, 72, 64, 58, 52):
        lat_f, dev_f = _load_font_pair(fsize, bold=True)
        space_w = d.textlength(" ", font=lat_f)
        cur, cur_w, tmp_lines = [], 0.0, []
        for wi, dw in enumerate(disp_words):
            ww = _measure_mixed_line(d, dw, lat_f, dev_f)
            add_w = ww if not cur else space_w + ww
            if cur and cur_w + add_w > max_line_w:
                tmp_lines.append(cur)
                cur, cur_w = [(wi, dw, ww)], ww
            else:
                cur.append((wi, dw, ww))
                cur_w += add_w
        if cur:
            tmp_lines.append(cur)
        if len(tmp_lines) <= 3:
            chosen_pair, lines, line_h, chosen_size = (lat_f, dev_f), tmp_lines, int(fsize * line_mult), fsize
            break
    if chosen_pair is None:
        lat_f, dev_f = _load_font_pair(46, bold=True)
        chosen_pair = (lat_f, dev_f)
        chosen_size = 46
        lines = [[(i, dw, _measure_mixed_line(d, dw, lat_f, dev_f)) for i, dw in enumerate(disp_words)]]
        line_h = int(46 * line_mult)

    lat_f, dev_f = chosen_pair
    total_h = len(lines) * line_h
    y = 920 - total_h // 2
    space_w = d.textlength(" ", font=lat_f)
    lat_asc, _ = lat_f.getmetrics() if hasattr(lat_f, "getmetrics") else (chosen_size, 0)
    dev_asc, _ = dev_f.getmetrics() if hasattr(dev_f, "getmetrics") else (chosen_size, 0)
    asc = max(lat_asc, dev_asc) if is_hi else lat_asc

    strip_top = max(695, y - 40)
    strip_bot = min(1245, y + total_h + 34)
    draw_rounded_card(d, (SAFE_X_LEFT - 12, strip_top, SAFE_X_RIGHT + 14, strip_bot), 28,
                      (8, 12, 24, 152), (*palette["accent"], 70), width=2)
    d.rounded_rectangle((SAFE_X_LEFT - 12, strip_top + 22, SAFE_X_LEFT, strip_bot - 22), radius=6, fill=(*palette["accent"], 255))

    for li, line in enumerate(lines):
        by = y + li * line_h + asc
        cur_x = SAFE_X_LEFT + 28
        for wi, dw, ww in line:
            col = (*palette["accent"], 255) if wi == hi_idx else (255, 255, 255, 255)
            _draw_mixed_line(d, cur_x + 4, by + 6, dw, lat_f, dev_f, (0, 0, 0, 215))
            # Avoid heavy synthetic stroke on Devanagari so shirorekha stays crisp
            sw_val = 0 if _has_devanagari(dw) else 2
            _draw_mixed_line(d, cur_x, by, dw, lat_f, dev_f, col, stroke_width=sw_val,
                             stroke_fill=(5, 8, 16, 220) if sw_val else None)
            cur_x += ww + space_w

    if is_last:
        cta = CTA_BY_LANG.get(lang, CTA_BY_LANG["en"])
        lat_c, dev_c = _load_font_pair(32, bold=True)
        cw = _measure_mixed_line(d, cta, lat_c, dev_c) + 56
        draw_rounded_card(d, (SAFE_X_LEFT, 1295, int(SAFE_X_LEFT + cw), 1364), 34, (*palette["accent"], 245))
        _draw_mixed_pill_text(d, SAFE_X_LEFT + 28, 1308, cta, 32, (10, 15, 28, 255), bold=True)

    ov.save(out_path)
    return out_path

def build_zoompan_expr(cam_idx, frames):
    denom = max(frames - 1, 1)
    mode = cam_idx % 4
    if mode == 0:
        return f"zoompan=z='1+0.14*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={SHORT_W}x{SHORT_H}:fps={FPS}"
    if mode == 1:
        return f"zoompan=z='1.14-0.14*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={SHORT_W}x{SHORT_H}:fps={FPS}"
    if mode == 2:
        return f"zoompan=z='1.12':x='(iw-iw/zoom)*(on/{denom})':y='ih/2-(ih/zoom/2)':d={frames}:s={SHORT_W}x{SHORT_H}:fps={FPS}"
    return f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{denom})':y='ih/2-(ih/zoom/2)':d={frames}:s={SHORT_W}x{SHORT_H}:fps={FPS}"

def render_short_ffmpeg(badge_display, lang, short_script, palette, ai_image_path, audio_path, speech_duration, output_path="final_short.mp4"):
    total_dur = get_audio_duration(audio_path)
    sync_dur = min(speech_duration, total_dur)

    beats = split_kinetic_beats(short_script, min_words=3, max_words=5)
    total_chars = sum(max(len(b), 1) for b in beats)
    beat_timings, cursor = [], 0.0
    for i, b in enumerate(beats):
        dur = max(0.3, total_dur - cursor) if i == len(beats) - 1 else sync_dur * (max(len(b), 1) / total_chars)
        beat_timings.append((b, cursor, cursor + dur, i == len(beats) - 1))
        cursor += dur

    num_segs = min(4, max(2, math.ceil(len(beat_timings) / 3)))
    per_seg = math.ceil(len(beat_timings) / num_segs)
    segments = [beat_timings[i:i + per_seg] for i in range(0, len(beat_timings), per_seg)]

    work_dir = "scenes_short"
    os.makedirs(work_dir, exist_ok=True)
    temp_files, seg_clips = [], []
    try:
        for s_idx, seg in enumerate(segments):
            seg_start = seg[0][1]
            seg_end = total_dur if s_idx == len(segments) - 1 else seg[-1][2]
            seg_dur = max(0.5, seg_end - seg_start)
            frames = max(12, int(round(seg_dur * FPS)))

            bg_path = os.path.join(work_dir, f"bg_{s_idx}.png")
            bg = prepare_vertical_ai_bg(ai_image_path, palette, variant=s_idx) if (ai_image_path and os.path.exists(ai_image_path)) else create_vertical_mesh_bg(palette, variant=s_idx)
            bg.save(bg_path, quality=92)
            temp_files.append(bg_path)

            inputs = ["-i", bg_path]
            fc_parts = [f"[0:v]{build_zoompan_expr(s_idx, frames)},fade=t=in:st=0:d=0.20,format=yuv420p[bg]"]
            cur_label = "bg"

            for b_local, (b_text, b_abs_s, b_abs_e, is_last) in enumerate(seg):
                cap_path = os.path.join(work_dir, f"cap_{s_idx}_{b_local}.png")
                render_short_caption_png(b_text, badge_display, lang, palette, cap_path, is_last=is_last)
                temp_files.append(cap_path)
                inputs.extend(["-framerate", str(FPS), "-loop", "1", "-t", f"{seg_dur + 0.5:.3f}", "-i", cap_path])

                t0 = max(0.0, b_abs_s - seg_start)
                t1 = seg_dur if b_local == len(seg) - 1 else max(t0 + 0.05, b_abs_e - seg_start)
                in_idx = b_local + 1
                ov_lbl, out_lbl = f"ov{b_local}", f"v{b_local}"
                enable_expr = f"gte(t,{t0:.3f})" if b_local == len(seg) - 1 else f"gte(t,{t0:.3f})*lt(t,{t1:.3f})"
                y_expr = f"if(lt(t-{t0:.3f},0.18),34*(1-(t-{t0:.3f})/0.18)*(1-(t-{t0:.3f})/0.18),0)"
                fc_parts.append(f"[{in_idx}:v]format=rgba,fade=t=in:st={t0:.3f}:d=0.14:alpha=1[{ov_lbl}]")
                fc_parts.append(f"[{cur_label}][{ov_lbl}]overlay=x=0:y='{y_expr}':enable='{enable_expr}':eval=frame:format=auto:shortest=1[{out_lbl}]")
                cur_label = out_lbl

            bar_x = f"-{SHORT_W}+{SHORT_W}*min(1,(t+{seg_start:.3f})/{max(total_dur, 0.1):.3f})"
            fc_parts.append(f"color=c={palette['hex']}:s={SHORT_W}x12:r={FPS}:d={seg_dur + 0.5:.3f}[bar]")
            fc_parts.append(f"[{cur_label}]drawbox=x=0:y=186:w={SHORT_W}:h=12:color=0x0f172a@0.72:t=fill[vtrk]")
            fc_parts.append(f"[vtrk][bar]overlay=x='{bar_x}':y=186:eval=frame:format=auto:shortest=1,format=yuv420p[vout]")

            clip_path = os.path.join(work_dir, f"seg_{s_idx}.mp4")
            temp_files.append(clip_path)
            cmd = [
                "ffmpeg", "-y", *inputs,
                "-filter_complex", ";".join(fc_parts),
                "-map", "[vout]", "-t", f"{seg_dur:.3f}",
                "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-pix_fmt", "yuv420p", "-an", clip_path
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            seg_clips.append(clip_path)
            print(f"Rendered Short segment {s_idx + 1}/{len(segments)} ({seg_dur:.1f}s)")

        concat_txt = os.path.join(work_dir, "concat.txt")
        temp_files.append(concat_txt)
        with open(concat_txt, "w", encoding="utf-8") as f:
            for p in seg_clips:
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
            os.rmdir(work_dir)
        except OSError:
            pass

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

def upload_short(video_path, title, description, tags, lang="en"):
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"]
    )
    youtube = build("youtube", "v3", credentials=creds)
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
                "Exiting cleanly with status 0; Shorts history unchanged so the next run retries this same language."
            )
            return None
        raise
    video_id = response["id"]
    print(f"Uploaded Short ID ({lang.upper()}): {video_id}")
    return video_id

if __name__ == "__main__":
    used_shorts = load_json_list(SHORTS_HISTORY_FILE)
    used_long_topics = load_json_list(LONG_HISTORY_FILE)
    lang = choose_next_language(used_shorts)
    print(f"Selected language for this Short (history count={len(used_shorts)}): {'HINDI' if lang == 'hi' else 'ENGLISH'} ({lang})")
    if lang == "hi":
        check_hindi_font_support()

    palette = random.choice(PALETTES)
    target_seconds, min_words, max_words = pick_target_length(lang=lang)
    print(f"Target Short length: ~{target_seconds}s ({min_words}-{max_words} words, {lang.upper()})")

    meta = generate_short_metadata(used_shorts, used_long_topics, target_seconds, min_words, max_words, lang=lang)
    script_text = meta["short_script"].strip()
    if not script_text:
        raise ValueError("Gemini returned an empty short_script.")

    fetcher = PollinationsFetcher(enabled=ENABLE_POLLINATIONS, max_images=POLLINATIONS_MAX_IMAGES)
    cand_prompt = (meta.get("image_prompt") or "").strip()
    v_prompt = cand_prompt if len(re.findall(r"[a-zA-Z]{3,}", cand_prompt)) >= 3 else DEFAULT_VERTICAL_THEMES.get(meta["badge"], DEFAULT_VERTICAL_THEMES["AI & TECH"])
    ai_hero = fetcher.fetch_image(v_prompt, "ai_short_0.jpg", width=432, height=768)

    asyncio.run(generate_voiceover(script_text, output_path="short_voice.mp3", lang=lang))
    raw_dur = get_audio_duration("short_voice.mp3")

    if raw_dur < 12.5:
        print(f"Initial script too short ({raw_dur:.1f}s); retrying for a fuller 20-25s script...")
        retry_min, retry_max = (48, 56) if lang == "hi" else (52, 60)
        meta = generate_short_metadata(used_shorts, used_long_topics, 22, retry_min, retry_max, lang=lang)
        script_text = meta["short_script"].strip()
        if not script_text:
            raise ValueError("Gemini returned an empty short_script on retry.")
        asyncio.run(generate_voiceover(script_text, output_path="short_voice.mp3", lang=lang))

    short_audio_path, speech_dur = fit_audio_duration("short_voice.mp3")
    print(f"Using {'Pollinations AI + Option 1 motion graphics' if ai_hero else 'Option 1 animated graphics'} ({lang.upper()}).")
    short_file, short_dur = render_short_ffmpeg(meta["badge_display"], lang, script_text, palette, ai_hero, short_audio_path, speech_dur)
    print(f"Short rendered ({short_dur:.1f}s total, {speech_dur:.1f}s spoken, {lang.upper()}).")

    raw_title = meta["short_title"].strip()
    final_title = raw_title if "#shorts" in raw_title.lower() else f"{raw_title[:90]} #Shorts"
    final_desc = f"{meta['description'].strip()}\n\n#Shorts"
    final_tags = list(dict.fromkeys(list(meta.get("tags", [])) + ["Shorts"]))

    try:
        video_id = upload_short(short_file, final_title, final_desc, final_tags, lang=lang)
        if video_id:
            save_used_short(raw_title)
            print(f"Saved '{raw_title}' to {SHORTS_HISTORY_FILE}")
        else:
            print("Skipped saving Short to history due to uploadLimitExceeded; will retry on next scheduled run.")
    finally:
        _cleanup_files([ai_hero, short_file])
