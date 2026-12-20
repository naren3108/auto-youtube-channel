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

HIGH_RPM_CATEGORIES = [
    ("AI & TECH", "Free AI tools, automation workflows, and prompt engineering that save time or make money"),
    ("FINANCE", "Personal finance, tax-saving strategies, credit scores, and escaping paycheck-to-paycheck living"),
    ("INVESTING", "Index funds, dividend investing, compounding, and beginner wealth-building mistakes"),
    ("BUSINESS", "Low-cost online side hustles, digital products, and scalable passive income ideas"),
    ("PRODUCTIVITY", "High-income skills, career growth hacks, and time-management systems for professionals")
]

VOICE = "en-US-AndrewNeural"

PALETTES = [
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},   # Sky Blue
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},   # Emerald Green
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},   # Gold
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},  # Violet
]

def generate_script_and_metadata():
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    badge, category_desc = random.choice(HIGH_RPM_CATEGORIES)
    seed = random.randint(1000, 99999)
    prompt = f"""
    Invent a unique, specific, high-search-volume YouTube explainer video topic in this category: {category_desc}.
    (Randomness seed: {seed} — make sure this is a fresh, specific angle, not a generic overview.)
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

    
