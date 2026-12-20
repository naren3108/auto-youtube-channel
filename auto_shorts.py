import os
import re
import json
import math
import random
import asyncio
import textwrap
import subprocess
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google import genai
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SHORTS_HISTORY_FILE = "used_shorts.json"
LONG_HISTORY_FILE = "used_topics.json"

SHORT_MAX_SECONDS = 19.5
VOICE = "en-US-AndrewNeural"
VOICE_RATE = "+6%"

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation hacks, and prompt engineering shortcuts that save time or money"),
    ("FINANCE", "Quick personal finance rules, credit score secrets, tax tips, and money mistakes to avoid"),
    ("INVESTING", "Index funds, compounding math, dividend basics, and costly beginner investing traps"),
    ("BUSINESS", "Zero-cost side hustles, digital product ideas, and practical online income tactics"),
    ("PRODUCTIVITY", "High-income skills, career moves, and sharp daily focus or time-management systems")
]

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

def generate_short_metadata(used_shorts, used_long_topics):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_combined = used_shorts[-100:] + used_long_topics[-30:]
    avoid_list = "\n".join(f"- {t}" for t in avoid_combined) if avoid_combined else "None yet."

    prompt = f"""
    Invent a completely NEW, sharp, curiosity-driven YouTube Short topic in this category: {category_desc}.
    (Randomness seed: {seed})

    STRICT RULE - Do NOT repeat, reword, or closely overlap with any of these previously published titles:
    {avoid_list}

    Target a global English-speaking audience (US/UK/Canada/India).
    Return ONLY valid JSON with these exact keys:
    - "short_title": punchy curiosity-hook title under 55 characters (do not include #Shorts)
    - "short_script": strictly 40 to 46 words (3 to 4 short, punchy plain-text spoken sentences) designed to read aloud in 15 to 20 seconds. Sentence 1 must be a bold scroll-stopping hook. Sentences 2 to 3 deliver one concrete, actionable insight or number. Final sentence is a quick subscribe call to action. No stage directions, no markdown, no bullet symbols.
    - "description": 2-line YouTube Short description summarizing the takeaway, plus 4 relevant hashtags
    - "tags": list of 8 relevant high-search-volume tags
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"}
    )
    data = json.loads(response.text)
    data["badge"] = badge
    return data

async def generate_voiceover(text, output_path="short_voice.mp3"):
    communicate = edge_tts.Communicate(text, VOICE, rate=VOICE_RATE)
    await communicate.save(output_path)

def cap_audio_duration(audio_path, max_seconds=SHORT_MAX_SECONDS, out_path="short_voice_fit.mp3"):
    audio = AudioFileClip(audio_path)
    duration = audio.duration
    audio.close()
    if duration <= max_seconds:
        return audio_path
    ratio = duration / max_seconds
    if ratio <= 1.5:
        subprocess.run(
            ["ffmpeg", "-y", "-i", audio_path, "-filter:a", f"atempo={ratio:.3f}", out_path],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        return out_path
    subprocess.run(
        ["ffmpeg", "-y", "-i", audio_path, "-filter:a", "atempo=1.35", "-t", str(max_seconds), out_path],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    return out_path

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

    # Keep all text inside the YouTube Shorts safe zone: x=80..920, y=270..1360
    for i, chunk in enumerate(chunks):
        img = Image.new("RGB", (1080, 1920), color=palette["bg"])
        draw = ImageDraw.Draw(img)

        # Progress bar positioned safely near the top
        progress_width = int(1080 * ((i + 1) / total))
        draw.rectangle([(0, 190), (1080, 208)], fill=palette["bar"])
        draw.rectangle([(0, 190), (progress_width, 208)], fill=palette["accent"])

        # Category badge
        draw.rectangle([(80, 270), (470, 345)], fill=palette["accent"])
        draw.text((110, 286), badge[:14], fill=(15, 23, 42), font=font_badge)

        # Vertical accent bar + large centered hook text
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

def assemble_short(slide_paths, chunks, audio_path, output_path="final_short.mp4"):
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

    meta = generate_short_metadata(used_shorts, used_long_topics)
    script_text = meta["short_script"].strip()
    if not script_text:
        raise ValueError("Gemini returned an empty short_script.")

    asyncio.run(generate_voiceover(script_text, output_path="short_voice.mp3"))
    short_audio_path = cap_audio_duration("short_voice.mp3", max_seconds=SHORT_MAX_SECONDS)
    slides, chunks = create_short_slides(meta["badge"], script_text, palette)
    short_file, short_dur = assemble_short(slides, chunks, short_audio_path)
    print(f"Short rendered ({short_dur:.1f}s).")

    raw_title = meta["short_title"].strip()
    final_title = raw_title if "#shorts" in raw_title.lower() else f"{raw_title[:90]} #Shorts"
    final_desc = f"{meta['description'].strip()}\n\n#Shorts"
    final_tags = list(dict.fromkeys(list(meta.get("tags", [])) + ["Shorts"]))

    upload_short(short_file, final_title, final_desc, final_tags)
    save_used_short(raw_title)
    print(f"Saved '{raw_title}' to {SHORTS_HISTORY_FILE}")
