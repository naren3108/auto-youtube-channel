# auto_youtube.py - Long-form YouTube automation with trend search, Gemini fallback & TTS retries
import os
import re
import html
import json
import time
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

HISTORY_FILE = "used_topics.json"

# Long-form only (auto_shorts.py handles Shorts separately)
UPLOAD_LONG_VIDEO = True
UPLOAD_SHORT = False

# Live trend settings (uses optional YT_API_KEY secret; falls back to evergreen if unset)
USE_TRENDS_RATIO = 0.75   # 75% trending angles, 25% evergreen topics
TREND_LOOKBACK_DAYS = 7   # Look at top-viewed videos published in the last 7 days

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation workflows, and prompt engineering that save time or make money"),
    ("FINANCE", "Personal finance, tax-saving strategies, credit scores, and escaping paycheck-to-paycheck living"),
    ("INVESTING", "Index funds, dividend investing, compounding, and beginner wealth-building mistakes"),
    ("BUSINESS", "Low-cost online side hustles, digital products, and scalable passive income ideas"),
    ("PRODUCTIVITY", "High-income skills, career growth hacks, and time-management systems for professionals")
]

TRENDING_QUERIES = {
    "AI & TECH": [
        "free AI tools",
        "AI automation workflow",
        "new AI app update",
        "ChatGPT Gemini tips"
    ],
    "FINANCE": [
        "personal finance tips",
        "tax saving strategy",
        "credit score tips",
        "money saving rules"
    ],
    "INVESTING": [
        "index fund investing",
        "dividend investing",
        "stock market beginner",
        "wealth building strategy"
    ],
    "BUSINESS": [
        "AI side hustle",
        "online business ideas",
        "passive income ideas",
        "digital products business"
    ],
    "PRODUCTIVITY": [
        "productivity system",
        "high income skills",
        "time management tips",
        "career growth strategy"
    ]
}

VOICE_FALLBACKS = [
    "en-US-AndrewNeural",
    "en-US-GuyNeural",
    "en-US-ChristopherNeural",
    "en-US-BrianNeural",
]
TTS_CHUNK_MAX_CHARS = 1200
TTS_CHUNK_RETRIES = 2
TTS_CHUNK_DELAY = 0.6

PALETTES = [
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},
]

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
        json.dump(topics, f, indent=2)

def is_too_similar(candidate, used_titles):
    cand_words = set(re.findall(r"[a-z0-9]+", candidate.lower())) - {
        "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
        "from", "into", "free", "best", "top", "new", "tips", "guide", "you", "can"
    }
    if not cand_words:
        return False
    for old in used_titles[-100:]:
        old_words = set(re.findall(r"[a-z0-9]+", old.lower())) - {
            "the", "and", "for", "with", "how", "what", "why", "your", "this", "that",
            "from", "into", "free", "best", "top", "new", "tips", "guide", "you", "can"
        }
        if not old_words:
            continue
        overlap = len(cand_words & old_words) / min(len(cand_words), len(old_words))
        if overlap >= 0.7:
            return True
    return False

def fetch_trending_titles(badge, used_titles, video_duration="medium"):
    api_key = os.environ.get("YT_API_KEY", "").strip()
    if not api_key:
        print("YT_API_KEY not found - falling back to evergreen topic generation.")
        return [], None

    if random.random() > USE_TRENDS_RATIO:
        print("Scheduled evergreen run (mixing evergreen with trends).")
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
        print(f"Found {len(top)} live trending references for '{query}' ({badge}).")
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

def generate_script_and_metadata(used_topics):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_list = "\n".join(f"- {t}" for t in used_topics[-100:]) if used_topics else "None yet."
    trend_lines, trend_query = fetch_trending_titles(badge, used_topics, video_duration="medium")

    if trend_lines:
        trend_block = (
            f"LIVE YOUTUBE TRENDING VIDEOS (past {TREND_LOOKBACK_DAYS} days for '{trend_query}'):\n"
            + "\n".join(trend_lines)
            + "\n\nPick ONE high-interest theme or viewer problem behind these top-viewed videos and craft a completely ORIGINAL, "
            "practical 8-to-9 minute explainer video targeting the same audience demand. Do NOT copy any title word-for-word "
            "and do NOT invent unverified breaking news, prices, or release dates."
        )
    else:
        trend_block = (
            f"Invent a completely NEW, specific, evergreen high-search-volume YouTube explainer video topic in this category: {category_desc}."
        )

    prompt = f"""
    {trend_block}
    (Randomness seed: {seed})

    STRICT RULE - Do NOT repeat, reword, or closely overlap with any of these previously published video titles:
    {avoid_list}

    Target a global English-speaking audience (US/UK/Canada/India) for an 8-to-9 minute video.
    Return ONLY valid JSON with these exact keys:
    - "title": high-CTR SEO title under 65 characters
    - "thumb_text": 3 to 4 punchy ALL-CAPS words for the thumbnail
    - "description": 4-line YouTube description explaining what viewers will learn, plus 5 relevant hashtags
    - "tags": list of 10 high-search-volume tags
    - "script": a 1,350-word spoken narration script in plain text. Start with a strong 15-second hook, break into clear numbered points with practical real-world examples, and end with a call to subscribe. No stage directions, no markdown, no bullet symbols.
    """
    data = generate_json_with_fallback(
        client,
        prompt,
        required_keys=("title", "thumb_text", "description", "tags", "script"),
        non_empty_key="script"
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

async def generate_voiceover(text, output_path="voice.mp3", rate="+2%"):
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


def get_font(size, bold=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

def create_thumbnail(thumb_text, badge, palette, output_path="thumbnail.jpg"):
    img = Image.new("RGB", (1280, 720), color=palette["bg"])
    draw = ImageDraw.Draw(img)

    draw.rectangle([(20, 20), (1260, 700)], outline=palette["accent"], width=12)
    draw.rectangle([(60, 60), (390, 120)], fill=palette["accent"])
    draw.text((85, 72), badge, fill=(15, 23, 42), font=get_font(32, bold=True))

    font_big = get_font(110, bold=True)
    wrapped = textwrap.fill(thumb_text.upper(), width=14)
    draw.multiline_text((90, 200), wrapped, fill=(255, 255, 255), font=font_big, spacing=20)

    img.save(output_path, quality=95)
    return output_path

def create_slides(title, script, palette):
    sentences = [s.strip() for s in script.replace("!", ".").replace("?", ".").split(".") if s.strip()]
    chunks = [". ".join(sentences[i:i+2]) + "." for i in range(0, len(sentences), 2)]
    slide_paths = []
    total = max(len(chunks), 1)

    font_title = get_font(36, bold=True)
    font_body = get_font(34, bold=False)

    for i, chunk in enumerate(chunks):
        img = Image.new("RGB", (1280, 720), color=palette["bg"])
        draw = ImageDraw.Draw(img)

        draw.rectangle([(0, 0), (1280, 105)], fill=palette["bar"])
        draw.text((50, 32), title[:58], fill=palette["accent"], font=font_title)

        wrapped = textwrap.fill(chunk, width=48)
        draw.multiline_text((75, 200), wrapped, fill=(241, 245, 249), font=font_body, spacing=20)

        progress_width = int(1280 * ((i + 1) / total))
        draw.rectangle([(0, 706), (1280, 720)], fill=palette["bar"])
        draw.rectangle([(0, 706), (progress_width, 720)], fill=palette["accent"])

        path = f"slide_{i}.png"
        img.save(path)
        slide_paths.append(path)
    return slide_paths, chunks

def assemble_video(slide_paths, chunks, audio_path, output_path, temp_audio):
    audio = AudioFileClip(audio_path)
    total_chars = sum(max(len(c), 1) for c in chunks)
    clips = []
    for path, chunk in zip(slide_paths, chunks):
        dur = audio.duration * (max(len(chunk), 1) / total_chars)
        clips.append(ImageClip(path).set_duration(dur))
    final_video = concatenate_videoclips(clips, method="compose").set_audio(audio)
    final_video.write_videofile(
        output_path,
        fps=24,
        codec="libx264",
        audio_codec="aac",
        temp_audiofile=temp_audio,
        remove_temp=True,
        threads=4
    )
    final_duration = audio.duration
    final_video.close()
    audio.close()
    return output_path, final_duration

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

def upload_video(youtube, video_path, title, description, tags, thumb_path=None):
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
    print(f"Uploaded Video ID: {video_id}")

    if thumb_path:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(thumb_path)
        ).execute()
        print("Custom thumbnail uploaded successfully.")
    return video_id

if __name__ == "__main__":
    used_topics = load_used_topics()
    palette = random.choice(PALETTES)
    meta = generate_script_and_metadata(used_topics)
    youtube = build_youtube_client()

    if UPLOAD_LONG_VIDEO and meta.get("script"):
        asyncio.run(generate_voiceover(meta["script"], output_path="voice.mp3", rate="+2%"))
        thumb_file = create_thumbnail(meta["thumb_text"], meta["badge"], palette)
        slides, long_chunks = create_slides(meta["title"], meta["script"], palette)
        video_file, long_dur = assemble_video(
            slides, long_chunks, "voice.mp3", "final_video.mp4", "temp_long.m4a"
        )
        print(f"Long video rendered ({long_dur:.1f}s).")
        upload_video(
            youtube,
            video_file,
            meta["title"],
            meta["description"],
            meta["tags"],
            thumb_path=thumb_file
        )
        save_used_topic(meta["title"])
        print(f"Saved '{meta['title']}' to {HISTORY_FILE}")
