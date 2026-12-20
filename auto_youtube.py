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

# High-RPM Personal Finance & Investing sub-niches
TOPICS = [
    "Index Fund Investing Mistakes That Cost Beginners Thousands",
    "How to Build a $100,000 Emergency & Investment Portfolio from Scratch",
    "Credit Score Secrets Banks Never Tell You",
    "Smart Tax-Saving Strategies for Salaried Professionals",
    "Compound Interest Explained: How Small Monthly Investments Grow",
    "7 Wealth-Building Habits of Self-Made Millionaires",
    "Passive Income Streams That Actually Work Long-Term",
    "Retirement Planning Mistakes to Avoid in Your 30s and 40s",
    "How to Escape the Paycheck-to-Paycheck Cycle Permanently",
    "Dividend Investing vs Growth Stocks: Which Builds Wealth Faster?"
]

VOICE = "en-US-AndrewNeural"

# Rotating accent color palettes (RGB) so every video looks fresh
PALETTES = [
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},   # Sky Blue
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},   # Emerald Green
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},   # Gold
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},  # Violet
]

def generate_script_and_metadata():
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    chosen_topic = random.choice(TOPICS)
    prompt = f"""
    Create an engaging, high-retention 8-to-9 minute YouTube explainer video about: {chosen_topic}.
    Target a global English-speaking audience (US/UK/Canada/India).
    Return ONLY valid JSON with these exact keys:
    - "title": high-CTR SEO title under 65 characters
    - "thumb_text": 3 to 4 punchy ALL-CAPS words for the thumbnail (e.g. "STOP DOING THIS" or "$100K MONEY RULE")
    - "description": 4-line YouTube description with a disclaimer that this is educational content, plus 5 hashtags
    - "tags": list of 10 high-search-volume finance tags
    - "script": a 1,350-word spoken narration script in plain text. Start with a strong 15-second hook, break into clear numbered points with real-world examples, and end with a call to subscribe. No stage directions, no markdown, no bullet symbols.
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"}
    )
    return json.loads(response.text)

async def generate_voiceover(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(text, VOICE, rate="+2%")
    await communicate.save(output_path)

def get_font(size, bold=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()

def create_thumbnail(thumb_text, palette, output_path="thumbnail.jpg"):
    img = Image.new("RGB", (1280, 720), color=palette["bg"])
    draw = ImageDraw.Draw(img)

    # Bold border & accent bar
    draw.rectangle([(20, 20), (1260, 700)], outline=palette["accent"], width=12)
    draw.rectangle([(60, 60), (260, 120)], fill=palette["accent"])
    draw.text((85, 72), "FINANCE", fill=(15, 23, 42), font=get_font(32, bold=True))

    # Big centered punchy text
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

        # Header bar
        draw.rectangle([(0, 0), (1280, 105)], fill=palette["bar"])
        draw.text((50, 32), title[:58], fill=palette["accent"], font=font_title)

        # Main slide text
        wrapped = textwrap.fill(chunk, width=48)
        draw.multiline_text((75, 200), wrapped, fill=(241, 245, 249), font=font_body, spacing=20)

        # Bottom progress bar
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
            "categoryId": "27"  # Education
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

    # Upload custom thumbnail
    youtube.thumbnails().set(
        videoId=video_id,
        media_body=MediaFileUpload(thumb_path)
    ).execute()
    print("Custom thumbnail uploaded successfully.")

if __name__ == "__main__":
    palette = random.choice(PALETTES)
    meta = generate_script_and_metadata()
    asyncio.run(generate_voiceover(meta["script"]))
    thumb_file = create_thumbnail(meta["thumb_text"], palette)
    slides = create_slides(meta["title"], meta["script"], palette)
    video_file = assemble_video(slides)
    upload_to_youtube(video_file, thumb_file, meta)
