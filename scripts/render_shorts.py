#!/usr/bin/env python3
"""Render approved scripts into vertical MP4 Shorts using original text-card visuals."""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "content" / "queue.json"
OUT = ROOT / "output"
WIDTH, HEIGHT = 1080, 1920
FPS = 24


def font(size, bold=False):
    choices = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in choices:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap_words(draw, text, fnt, max_width):
    words, lines, current = text.split(), [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textbbox((0, 0), candidate, font=fnt)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            # Split exceptionally long words rather than allowing them off-screen.
            if draw.textbbox((0, 0), word, font=fnt)[2] > max_width:
                part = ""
                for char in word:
                    if draw.textbbox((0, 0), part + char, font=fnt)[2] > max_width and part:
                        lines.append(part)
                        part = char
                    else:
                        part += char
                current = part
            else:
                current = word
    if current:
        lines.append(current)
    return lines


def draw_card(text, label, out_path, index, total):
    image = Image.new("RGB", (WIDTH, HEIGHT), (13, 18, 35))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((62, 90, WIDTH - 62, HEIGHT - 90), radius=42, outline=(91, 165, 255), width=5)
    draw.text((100, 145), "KNOWLEDGE REVIEW", font=font(34, True), fill=(125, 190, 255))
    draw.text((100, 220), f"{index:02d} / {total:02d}", font=font(26), fill=(180, 190, 210))

    body_size = 64
    while body_size > 36:
        body_font = font(body_size, True)
        lines = wrap_words(draw, text, body_font, WIDTH - 210)
        line_height = int(body_size * 1.38)
        if len(lines) * line_height <= HEIGHT - 650:
            break
        body_size -= 4
    body_font = font(body_size, True)
    lines = wrap_words(draw, text, body_font, WIDTH - 210)
    line_height = int(body_size * 1.38)
    y = (HEIGHT - len(lines) * line_height) // 2
    for line in lines:
        box = draw.textbbox((0, 0), line, font=body_font)
        draw.text(((WIDTH - (box[2] - box[0])) // 2, y), line, font=body_font, fill=(250, 250, 255))
        y += line_height

    draw.rounded_rectangle((100, HEIGHT - 260, WIDTH - 100, HEIGHT - 190), radius=24, fill=(32, 48, 80))
    label_font = font(27, True)
    label_text = label[:48]
    draw.text((130, HEIGHT - 245), label_text, font=label_font, fill=(255, 220, 125))
    image.save(out_path, quality=92)


async def make_voice(text, path):
    communicate = edge_tts.Communicate(
        text, voice="en-US-AriaNeural", rate="+3%", volume="+0%"
    )
    await communicate.save(str(path))


def run(cmd):
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(map(str, cmd))}\n"
            f"{result.stderr[-5000:]}"
        )
    return result


def probe_duration(path, ffprobe):
    result = run([
        ffprobe, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ])
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError):
        raise RuntimeError(f"Could not read media duration for {path}: {result.stdout!r}")
    if duration <= 0:
        raise RuntimeError(f"Invalid media duration for {path}: {duration}")
    return duration


def render_item(item, ffmpeg, ffprobe):
    item_id = item.get("id", "unknown")
    slug = re.sub(r"[^a-z0-9]+", "-", item_id.lower()).strip("-") or "short"
    if item.get("review_status") != "approved":
        print(f"SKIP {slug}: review_status is not 'approved'")
        return False

    scenes = item.get("scenes", [])
    if not isinstance(scenes, list) or not scenes:
        raise ValueError(f"{item_id}: at least one scene is required")
    if not item.get("title") or not item.get("source_notes"):
        raise ValueError(f"{item_id}: title and source_notes are required")
    for number, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict) or not isinstance(scene.get("text"), str) or not scene["text"].strip():
            raise ValueError(f"{item_id}: scene {number} needs non-empty text")

    narration = " ".join(scene["text"].strip() for scene in scenes)
    work = OUT / f"work-{slug}"
    work.mkdir(parents=True, exist_ok=True)
    audio = work / "voice.mp3"
    asyncio.run(make_voice(narration, audio))
    audio_duration = probe_duration(audio, ffprobe)

    # Allocate each card a share of the actual narration duration, not a guessed
    # fixed words-per-second duration. This keeps the final scene aligned to VO.
    weights = [max(1, len(scene["text"].split())) for scene in scenes]
    total_weight = sum(weights)
    durations = [audio_duration * weight / total_weight for weight in weights]
    clips = []
    for idx, (scene, duration) in enumerate(zip(scenes, durations), 1):
        card = work / f"scene-{idx:02d}.png"
        draw_card(scene["text"].strip(), item["title"], card, idx, len(scenes))
        clip = work / f"scene-{idx:02d}.mp4"
        run([
            ffmpeg, "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(card),
            "-t", f"{duration:.3f}", "-vf", f"scale={WIDTH}:{HEIGHT},format=yuv420p",
            "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-an", str(clip)
        ])
        clips.append(clip)

    concat = work / "concat.txt"
    concat.write_text(
        "".join(f"file '{clip.as_posix()}'\n" for clip in clips),
        encoding="utf-8"
    )
    silent_video = work / "silent.mp4"
    run([
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-r", str(FPS), str(silent_video)
    ])

    final = OUT / f"{slug}.mp4"
    run([
        ffmpeg, "-y", "-i", str(silent_video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "128k", "-shortest",
        "-movflags", "+faststart", str(final)
    ])
    print(f"RENDERED {final} ({audio_duration:.1f}s narration)")
    return True


def main():
    ffmpeg = os.environ.get("FFMPEG_BIN", "ffmpeg")
    ffprobe = os.environ.get("FFPROBE_BIN", "ffprobe")
    if not QUEUE.exists():
        raise FileNotFoundError(f"Content queue not found: {QUEUE}")
    OUT.mkdir(parents=True, exist_ok=True)
    data = json.loads(QUEUE.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("content/queue.json must contain an 'items' array")

    rendered = 0
    failures = []
    for item in data["items"]:
        try:
            rendered += bool(render_item(item, ffmpeg, ffprobe))
        except Exception as exc:
            failures.append(f"{item.get('id', 'unknown')}: {exc}")
            print(f"ERROR {failures[-1]}")
    print(f"SUMMARY: {rendered} rendered, {len(data['items']) - rendered - len(failures)} skipped, {len(failures)} failed")
    if failures:
        raise RuntimeError("One or more Shorts failed:\n" + "\n".join(failures))


if __name__ == "__main__":
    main()
