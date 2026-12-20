import os
import json
import asyncio
import textwrap
import edge_tts
from PIL import Image, ImageDraw, ImageFont
from google import genai
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# === CHANGE YOUR TOPIC HERE ===
NICHE = "Personal Finance & Smart Money Habits"
VOICE = "en-US-AndrewNeural"

def generate_script_and_metadata():
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = f"""
    Create a YouTube explainer video for the niche: {NICHE}.
    Return ONLY valid JSON with these exact keys:
    - "title": catchy SEO title under 65 characters
    - "description": 3-line YouTube description with hashtags
    - "tags": list of 8 relevant tags
    - "script": a 250-word spoken narration script in plain text (no stage directions, no bullet symbols)
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"}
    )
    return json.loads(response.text)

async def generate_voiceover(text, output_path="voice.mp3"):
    communicate = edge_tts.Communicate(text, VOICE)
    await communicate.save(output_path)

def create_slides(title, script):
    sentences = [s.strip() for s in script.replace("!", ".").replace("?", ".").split(".") if s.strip()]
    chunks = [". ".join(sentences[i:i+2]) + "." for i in range(0, len(sentences), 2)]
    slide_paths = []

    for i, chunk in enumerate(chunks):
        img = Image.new("RGB", (1280, 720), color=(18, 22, 32))
        draw = ImageDraw.Draw(img)
        try:
            font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
            font_body = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
        except Exception:
            font_title = font_body = ImageFont.load_default()

        draw.rectangle([(0, 0), (1280, 110)], fill=(30, 41, 59))
        draw.text((50, 32), title[:55], fill=(56, 189, 248), font=font_title)

        wrapped = textwrap.fill(chunk, width=50)
        draw.multiline_text((70, 210), wrapped, fill=(241, 245, 249), font=font_body, spacing=18)

        path = f"slide_{i}.png"
        img.save(path)
        slide_paths.append(path)
    return slide_paths

def assemble_video(slide_paths, audio_path="voice.mp3", output_path="final_video.mp4"):
    audio = AudioFileClip(audio_path)
    duration_per_slide = audio.duration / max(len(slide_paths), 1)
    clips = [ImageClip(p).set_duration(duration_per_slide) for p in slide_paths]
    final_video = concatenate_videoclips(clips, method="compose").set_audio(audio)
    final_video.write_videofile(output_path, fps=24, codec="libx264", audio_codec="aac")
    return output_path

def upload_to_youtube(video_path, meta):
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
            "categoryId": "22"
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    print(f"Uploaded Video ID: {response['id']}")

if __name__ == "__main__":
    meta = generate_script_and_metadata()
    asyncio.run(generate_voiceover(meta["script"]))
    slides = create_slides(meta["title"], meta["script"])
    video_file = assemble_video(slides)
    upload_to_youtube(video_file, meta)
