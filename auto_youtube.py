import os
import json
import random
import asyncio
import textwrap
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google import genai
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

HISTORY_FILE = "used_topics.json"

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation workflows, and prompt engineering that save time or make money"),
    ("FINANCE", "Personal finance, tax-saving strategies, credit scores, and escaping paycheck-to-paycheck living"),
    ("INVESTING", "Index funds, dividend investing, compounding, and beginner wealth-building mistakes"),
    ("BUSINESS", "Low-cost online side hustles, digital products, and scalable passive income ideas"),
    ("PRODUCTIVITY", "High-income skills, career growth hacks, and time-management systems for professionals")
]

VOICE = "en-US-AndrewNeural"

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
                return json.load(f)
            except json.JSONDecodeError:
                return []
    return []

def save_used_topic(title):
    topics = load_used_topics()
    topics.append(title)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(topics, f, indent=2)

def generate_script_and_metadata(used_topics):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)

    avoid_list = "\n".join(f"- {t}" for t in used_topics[-100:]) if used_topics else "None yet."

    prompt = f"""
    Invent a completely NEW, specific, high-search-volume YouTube explainer video topic in this category: {category_desc}.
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
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"}
    )
    data = json.loads(response.text)
    data["badge"] = badge
    return data

async def generate_voiceover(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(text, VOICE, rate="+2%")
    await communicate.save(output_path)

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
    return slide_paths

def assemble_video(slide_paths, audio_path="voice.mp3", output_path="final_video.mp4"):
    audio = AudioFileClip(audio_path)
    duration_per_slide = audio.duration / max(len(slide_paths), 1)
    clips = [ImageClip(p).set_duration(duration_per_slide) for p in slide_paths]
    final_video = concatenate_videoclips(clips, method="compose").set_audio(audio)
    final_video.write_videofile(output_path, fps=24, codec="libx264", audio_codec="aac", threads=4)
    return output_path

def upload_to_youtube(video_path, thumb_path, meta):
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
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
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

    youtube.thumbnails().set(
        videoId=video_id,
        media_body=MediaFileUpload(thumb_path)
    ).execute()
    print("Custom thumbnail uploaded successfully.")

if __name__ == "__main__":
    used_topics = load_used_topics()
    palette = random.choice(PALETTES)
    meta = generate_script_and_metadata(used_topics)
    asyncio.run(generate_voiceover(meta["script"]))
    thumb_file = create_thumbnail(meta["thumb_text"], meta["badge"], palette)
    slides = create_slides(meta["title"], meta["script"], palette)
    video_file = assemble_video(slides)
    upload_to_youtube(video_file, thumb_file, meta)
    save_used_topic(meta["title"])
    print(f"Saved '{meta['title']}' to {HISTORY_FILE}")
