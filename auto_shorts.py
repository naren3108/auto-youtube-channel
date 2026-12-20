# auto_shorts.py - 15-30s YouTube Shorts automation with trend search, Gemini fallback & TTS retries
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
from datetime import datetime, timedelta, timezone
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google import genai
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SHORTS_HISTORY_FILE = "used_shorts.json"
LONG_HISTORY_FILE = "used_topics.json"

SHORT_MIN_SECONDS = 15.0
SHORT_MAX_SECONDS = 29.5
VOICE_FALLBACKS = [
    "en-US-AndrewNeural",
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
    "en-US-BrianNeural",
]
VOICE_RATE = "+4%"
TTS_CHUNK_MAX_CHARS = 1200
TTS_CHUNK_RETRIES = 2
TTS_CHUNK_DELAY = 0.6

# Live trend settings (uses optional YT_API_KEY secret; falls back to evergreen if unset)
USE_TRENDS_RATIO = 0.75   # 75% trending angles, 25% evergreen topics
TREND_LOOKBACK_DAYS = 7   # Look at top-viewed Shorts/short videos published in the last 7 days

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation hacks, and prompt engineering shortcuts that save time or make money"),
    ("FINANCE", "Quick personal finance rules, credit score secrets, tax tips, and money mistakes to avoid"),
    ("INVESTING", "Index funds, compounding math, dividend basics, and costly beginner investing traps"),
    ("BUSINESS", "Zero-cost side hustles, digital product ideas, and practical online income tactics"),
    ("PRODUCTIVITY", "High-income skills, career moves, and sharp daily focus or time-management systems")
]

TRENDING_QUERIES = {
    "AI & TECH": [
        "free AI tools",
        "AI tips tricks",
        "AI automation",
        "ChatGPT Gemini hacks"
    ],
    "FINANCE": [
        "money saving tips",
        "personal finance rules",
        "credit score hacks",
        "tax tips"
    ],
    "INVESTING": [
        "investing tips",
        "index funds",
        "dividend investing",
        "investing mistakes"
    ],
    "BUSINESS": [
        "AI side hustle",
        "side hustle ideas",
        "passive income tips",
        "online business"
    ],
    "PRODUCTIVITY": [
        "productivity hacks",
        "time management tips",
        "high income skills",
        "study work smarter"
    ]
}

PALETTES = [
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},
]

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
        json.dump(topics, f, indent=2)

def is_too_similar(candidate, used_titles):
    cand_words = set(re.findall(r"[a-z0-9]+", candidate.lower())) - {
        "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
        "from", "into", "free", "best", "top", "new", "tips", "shorts", "you", "can"
    }
    if not cand_words:
        return False
    for old in used_titles[-130:]:
        old_words = set(re.findall(r"[a-z0-9]+", old.lower())) - {
            "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
            "from", "into", "free", "best", "top", "new", "tips", "shorts", "you", "can"
        }
        if not old_words:
            continue
        overlap = len(cand_words & old_words) / min(len(cand_words), len(old_words))
        if overlap >= 0.7:
            return True
    return False

def fetch_trending_titles(badge, used_titles, video_duration="short"):
    api_key = os.environ.get("YT_API_KEY", "").strip()
    if not api_key:
        print("YT_API_KEY not found - falling back to evergreen Short topic.")
        return [], None

    if random.random() > USE_TRENDS_RATIO:
        print("Scheduled evergreen Short run (mixing evergreen with trends).")
        return [], None

    query = random.choice(TRENDING_QUERIES[badge])
    published_after = (datetime.now(timezone.utc) - timedelta(days=TREND_LOOKBACK_DAYS)).strftime("%Y-%m-%dT00:00:00Z")

    try:
        yt_public = build("youtube", "v3", developerKey=api_key)
        search_resp = yt_public.search().list(
            part="snippet",
            q=query,
            type="video",
            order="viewCount",
            publishedAfter=published_after,
            relevanceLanguage="en",
            videoDuration=video_duration,
            maxResults=12
        ).execute()

        video_ids = [
            item["id"]["videoId"]
            for item in search_resp.get("items", [])
            if item.get("id", {}).get("videoId")
        ]
        if not video_ids:
            print(f"No recent trend hits for '{query}' - falling back to evergreen.")
            return [], query

        stats_resp = yt_public.videos().list(
            part="snippet,statistics",
            id=",".join(video_ids)
        ).execute()

        items = []
        for v in stats_resp.get("items", []):
            title = html.unescape(v.get("snippet", {}).get("title", "")).strip()
            views = int(v.get("statistics", {}).get("viewCount", 0) or 0)
            if title and not is_too_similar(title, used_titles):
                items.append((views, title))

        items.sort(key=lambda x: x[0], reverse=True)
        top = [f"- {t} ({v:,} views)" for v, t in items[:8]]
        print(f"Found {len(top)} live trending Short references for '{query}' ({badge}).")
        return top, query
    except Exception as e:
        print(f"Trend lookup skipped ({e}) - falling back to evergreen.")
        return [], query

def pick_target_length():
    target_seconds = random.randint(int(SHORT_MIN_SECONDS), 29)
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

def generate_short_metadata(used_shorts, used_long_topics, target_seconds, min_words, max_words):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_combined = used_shorts[-100:] + used_long_topics[-30:]
    avoid_list = "\n".join(f"- {t}" for t in avoid_combined) if avoid_combined else "None yet."
    trend_lines, trend_query = fetch_trending_titles(badge, avoid_combined, video_duration="short")

    if trend_lines:
        trend_block = (
            f"LIVE YOUTUBE TRENDING SHORTS/SHORT VIDEOS (past {TREND_LOOKBACK_DAYS} days for '{trend_query}'):\n"
            + "\n".join(trend_lines)
            + "\n\nPick ONE high-curiosity theme or takeaway inspired by these top-viewed videos and craft a completely ORIGINAL, "
            "punchy YouTube Short angle. Do NOT copy any title word-for-word and do NOT invent unverified breaking news, prices, or dates."
        )
    else:
        trend_block = (
            f"Invent a completely NEW, sharp, curiosity-driven evergreen YouTube Short topic in this category: {category_desc}."
        )

    prompt = f"""
    {trend_block}
    (Randomness seed: {seed})

    STRICT RULE - Do NOT repeat, reword, or closely overlap with any of these previously published titles:
    {avoid_list}

    Target a global English-speaking audience (US/UK/Canada/India).
    Return ONLY valid JSON with these exact keys:
    - "short_title": punchy curiosity-hook title under 55 characters (do not include #Shorts)
    - "short_script": a natural, punchy plain-text spoken script targeting about {target_seconds} seconds aloud (aim for {min_words} to {max_words} words, staying strictly within 38 to 75 words total so the Short runs flexibly between 15 and 30 seconds based on the idea). Use 3 to 6 short spoken sentences. Sentence 1 must be a bold scroll-stopping hook. Middle sentences deliver one concrete, actionable insight, example, or number. Final sentence is a quick subscribe call to action. No stage directions, no markdown, no bullet symbols.
    - "description": 2-line YouTube Short description summarizing the takeaway, plus 4 relevant hashtags
    - "tags": list of 8 relevant high-search-volume tags
    """
    data = generate_json_with_fallback(
        client,
        prompt,
        required_keys=("short_title", "short_script", "description", "tags"),
        non_empty_key="short_script"
    )
    data["badge"] = badge
    return data

def _clean_tts_text(text):
    text = (text or "").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", " - ").replace("\u2013", " - ")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

def _split_tts_chunks(text, max_chars=TTS_CHUNK_MAX_CHARS):
    cleaned = _clean_tts_text(text)
    if not cleaned:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    chunks = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            words = sentence.split()
            buf = ""
            for w in words:
                candidate = f"{buf} {w}".strip()
                if len(candidate) <= max_chars:
                    buf = candidate
                else:
                    if buf:
                        chunks.append(buf)
                    buf = w
            if buf:
                current = buf
            continue
        candidate = f"{current} {sentence}".strip()
        if len(candidate) <= max_chars:
            current = candidate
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
                safe_path = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
                f.write(f"file '{safe_path}'\n")
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file,
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k", output_path
                ],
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
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass

async def generate_voiceover(text, output_path="short_voice.mp3", rate=VOICE_RATE):
    chunks = _split_tts_chunks(text, max_chars=TTS_CHUNK_MAX_CHARS)
    if not chunks:
        raise ValueError("Cannot generate voiceover from empty script text.")

    stem = os.path.splitext(os.path.basename(output_path))[0]
    last_error = None

    for v_idx, voice in enumerate(VOICE_FALLBACKS):
        part_paths = []
        voice_failed = False
        for c_idx, chunk in enumerate(chunks):
            part_path = f"{stem}_part_{c_idx}.mp3"
            chunk_ok = False
            for attempt in range(1, TTS_CHUNK_RETRIES + 1):
                try:
                    if os.path.exists(part_path):
                        os.remove(part_path)
                    communicate = edge_tts.Communicate(chunk, voice, rate=rate)
                    await communicate.save(part_path)
                    if os.path.exists(part_path) and os.path.getsize(part_path) > 0:
                        chunk_ok = True
                        break
                    raise RuntimeError("edge-tts produced an empty audio file.")
                except Exception as e:
                    last_error = e
                    _cleanup_files([part_path])
                    print(
                        f"TTS {voice} chunk {c_idx + 1}/{len(chunks)} attempt {attempt}/{TTS_CHUNK_RETRIES} failed: {e}"
                    )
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
                print(f"Voiceover generated with {voice} ({len(chunks)} chunk(s)).")
                return
            finally:
                _cleanup_files(part_paths)
        else:
            _cleanup_files(part_paths)
            if v_idx < len(VOICE_FALLBACKS) - 1:
                print(f"Switching TTS voice from {voice} to {VOICE_FALLBACKS[v_idx + 1]}...")
                await asyncio.sleep(3)

    # Optional last-resort backup if gTTS is installed in requirements.txt
    try:
        from gtts import gTTS
        print("All Edge TTS voices failed; falling back to gTTS backup voice...")
        clean_full = _clean_tts_text(text)
        gTTS(text=clean_full, lang="en", tld="com").save(output_path)
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            print("Voiceover generated with gTTS backup.")
            return
    except ImportError:
        print("Tip: Add 'gTTS' to requirements.txt if Microsoft Edge TTS keeps throttling GitHub runner IPs.")
    except Exception as gtts_err:
        last_error = gtts_err
        print(f"gTTS fallback also failed: {gtts_err}")

    raise RuntimeError(f"Voiceover generation failed across all Edge TTS voices. Last error: {last_error}")


def get_audio_duration(audio_path):
    audio = AudioFileClip(audio_path)
    duration = audio.duration
    audio.close()
    return duration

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

def get_font(size, bold=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

def split_short_chunks(script, max_words=10):
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", script.strip()) if s.strip()]
    chunks = []
    for sentence in raw_sentences:
        words = sentence.split()
        if len(words) <= max_words:
            chunks.append(sentence)
        else:
            num_parts = math.ceil(len(words) / max_words)
            chunk_size = math.ceil(len(words) / num_parts)
            for i in range(0, len(words), chunk_size):
                part = " ".join(words[i:i+chunk_size])
                if part:
                    chunks.append(part)
    return chunks if chunks else [script.strip()]

def create_short_slides(badge, short_script, palette):
    chunks = split_short_chunks(short_script, max_words=10)
    slide_paths = []
    total = max(len(chunks), 1)

    font_badge = get_font(38, bold=True)
    font_body = get_font(62, bold=True)
    font_footer = get_font(32, bold=True)

    for i, chunk in enumerate(chunks):
        img = Image.new("RGB", (1080, 1920), color=palette["bg"])
        draw = ImageDraw.Draw(img)

        progress_width = int(1080 * ((i + 1) / total))
        draw.rectangle([(0, 190), (1080, 208)], fill=palette["bar"])
        draw.rectangle([(0, 190), (progress_width, 208)], fill=palette["accent"])

        draw.rectangle([(80, 270), (470, 345)], fill=palette["accent"])
        draw.text((110, 286), badge[:14], fill=(15, 23, 42), font=font_badge)

        draw.rectangle([(80, 560), (96, 1240)], fill=palette["accent"])
        wrapped = textwrap.fill(chunk, width=18)
        bbox = draw.multiline_textbbox((0, 0), wrapped, font=font_body, spacing=24)
        text_h = bbox[3] - bbox[1]
        y_pos = max(460, 880 - text_h // 2)
        draw.multiline_text((130, y_pos), wrapped, fill=(255, 255, 255), font=font_body, spacing=24)

        draw.text((80, 1340), "Follow for daily tips", fill=palette["accent"], font=font_footer)

        path = f"short_slide_{i}.png"
        img.save(path)
        slide_paths.append(path)
    return slide_paths, chunks

def assemble_short(slide_paths, chunks, audio_path, speech_duration, output_path="final_short.mp4"):
    audio = AudioFileClip(audio_path)
    total_chars = sum(max(len(c), 1) for c in chunks)
    sync_dur = min(speech_duration, audio.duration)
    trailing_hold = max(0.0, audio.duration - sync_dur)

    clips = []
    for i, (path, chunk) in enumerate(zip(slide_paths, chunks)):
        dur = sync_dur * (max(len(chunk), 1) / total_chars)
        if i == len(slide_paths) - 1:
            dur += trailing_hold
        clips.append(ImageClip(path).set_duration(dur))

    final_video = concatenate_videoclips(clips, method="compose").set_audio(audio)
    final_video.write_videofile(
        output_path,
        fps=24,
        codec="libx264",
        audio_codec="aac",
        temp_audiofile="temp_short.m4a",
        remove_temp=True,
        threads=4
    )
    final_duration = audio.duration
    final_video.close()
    audio.close()
    return output_path, final_duration

def upload_short(video_path, title, description, tags):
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
            "categoryId": "28"
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    video_id = response["id"]
    print(f"Uploaded Short ID: {video_id}")
    return video_id

if __name__ == "__main__":
    used_shorts = load_json_list(SHORTS_HISTORY_FILE)
    used_long_topics = load_json_list(LONG_HISTORY_FILE)
    palette = random.choice(PALETTES)

    target_seconds, min_words, max_words = pick_target_length()
    print(f"Target Short length: ~{target_seconds}s ({min_words}-{max_words} words)")

    meta = generate_short_metadata(used_shorts, used_long_topics, target_seconds, min_words, max_words)
    script_text = meta["short_script"].strip()
    if not script_text:
        raise ValueError("Gemini returned an empty short_script.")

    asyncio.run(generate_voiceover(script_text, output_path="short_voice.mp3"))
    raw_dur = get_audio_duration("short_voice.mp3")

    if raw_dur < 12.5:
        print(f"Initial script too short ({raw_dur:.1f}s); retrying for a fuller 20-25s script...")
        meta = generate_short_metadata(used_shorts, used_long_topics, 22, 52, 60)
        script_text = meta["short_script"].strip()
        if not script_text:
            raise ValueError("Gemini returned an empty short_script on retry.")
        asyncio.run(generate_voiceover(script_text, output_path="short_voice.mp3"))

    short_audio_path, speech_dur = fit_audio_duration("short_voice.mp3")
    slides, chunks = create_short_slides(meta["badge"], script_text, palette)
    short_file, short_dur = assemble_short(slides, chunks, short_audio_path, speech_dur)
    print(f"Short rendered ({short_dur:.1f}s total, {speech_dur:.1f}s spoken).")

    raw_title = meta["short_title"].strip()
    final_title = raw_title if "#shorts" in raw_title.lower() else f"{raw_title[:90]} #Shorts"
    final_desc = f"{meta['description'].strip()}\n\n#Shorts"
    final_tags = list(dict.fromkeys(list(meta.get("tags", [])) + ["Shorts"]))

    upload_short(short_file, final_title, final_desc, final_tags)
    save_used_short(raw_title)
    print(f"Saved '{raw_title}' to {SHORTS_HISTORY_FILE}")
