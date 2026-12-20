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
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},   # Sky Blue
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},   # Emerald Green
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},   # Gold
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},  # Violet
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

    # Pass the last 100 titles so Gemini strictly avoids repeating them
    avoid_list = "\n".join(f"- {t}" for t in used_topics[-100:]) if used_topics else "None yet."

    prompt = f"""
    Invent a completely NEW, specific, high-search-volume YouTube explainer video topic in this category: {category_desc}.
    (Randomness seed: {seed})

    STRICT RULE — Do NOT repeat, reword, or closely overlap with any of these
