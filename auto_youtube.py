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

# High-search, high-RPM AI Tools, Tech & Productivity topics
TOPICS = [
    "7 Free AI Tools That Feel Illegal to Know",
    "How to Use AI to Automate Your Daily Work and Save 10 Hours a Week",
    "5 AI Side Hustles Beginners Can Start With Zero Investment",
    "Top Free AI Apps Replacing Expensive Paid Software",
    "How to Learn Any New Skill 3x Faster Using AI Prompts",
    "6 Hidden Tech Tricks That Instantly Boost Your Productivity",
    "Best Free AI Tools for Students, Professionals, and Creators",
    "How to Build a Simple Automated Income Stream Using Free AI Tools",
    "5 Mistakes Everyone Makes When Using AI (And How to Fix Them)",
    "The Ultimate Beginner Guide to Prompt Engineering for Better Results"
]

VOICE = "en-US-AndrewNeural"

# Rotating dark-mode accent palettes (RGB)
PALETTES = [
    {"bg": (15, 23, 42), "bar": (30, 41, 59), "accent": (56, 189, 248)},   # Sky Blue
    {"bg": (17, 24, 39), "bar": (31, 41, 55), "accent": (52, 211, 153)},   # Emerald Green
    {"bg": (24, 24, 27), "bar": (39, 39, 42), "accent": (251, 191, 36)},   # Gold
    {"bg": (23, 20, 35), "bar": (40, 34, 60), "accent": (167, 139, 250)},  # Violet
]

def generate
