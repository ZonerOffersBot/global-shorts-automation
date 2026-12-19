#!/usr/bin/env python3
"""Upload rendered, approved Shorts to YouTube as UNLISTED videos.

Required environment variables:
  YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN

The refresh token must belong to the channel that is intended to receive uploads.
The local state file prevents repeat uploads when it is preserved between runs.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "content" / "queue.json"
OUT = ROOT / "output"
STATE_DIR = ROOT / "state"
LEDGER = STATE_DIR / "uploaded.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def slugify(value):
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "short"


def load_ledger():
    if not LEDGER.exists():
        return {}
    data = json.loads(LEDGER.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("state/uploaded.json must contain a JSON object")
    return data


def youtube_client():
    required = ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets/environment variables: " + ", ".join(missing))

    credentials = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    credentials.refresh(Request())
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def upload_one(youtube, item, video_path):
    title = str(item["title"]).strip()[:100]
    notes = item.get("source_notes", [])
    description = (
        "Original movie and entertainment commentary from Knowledge Review.\n\n"
        "Sources / research notes:\n"
        + "\n".join(f"- {note}" for note in notes)
        + "\n\n#Shorts #MovieFacts #KnowledgeReview"
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": title,
                "description": description[:5000],
                "tags": ["shorts", "movie facts", "entertainment", "Knowledge Review"],
                "categoryId": "24",
            },
            "status": {
                "privacyStatus": "unlisted",
                "selfDeclaredMadeForKids": False,
            },
        },
        media_body=MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True),
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
        if response is not None:
            return response["id"]
        time.sleep(1)
    raise RuntimeError("YouTube upload returned no video ID")


def main():
    if not QUEUE.exists():
        raise FileNotFoundError(QUEUE)
    items = json.loads(QUEUE.read_text(encoding="utf-8")).get("items", [])
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ledger = load_ledger()
    youtube = youtube_client()
    uploaded = skipped = 0

    for item in items:
        if item.get("review_status") != "approved":
            skipped += 1
            continue
        item_id = item.get("id")
        if not item_id:
            raise ValueError("Every queue item needs a stable id")
        if item_id in ledger:
            print(f"SKIP {item_id}: already recorded as uploaded ({ledger[item_id].get('video_id')})")
            skipped += 1
            continue
        video_path = OUT / f"{slugify(item_id)}.mp4"
        if not video_path.is_file():
            print(f"SKIP {item_id}: rendered file not found: {video_path}")
            skipped += 1
            continue
        try:
            video_id = upload_one(youtube, item, video_path)
        except HttpError as exc:
            raise RuntimeError(f"YouTube API upload failed for {item_id}: {exc}") from exc
        ledger[item_id] = {"video_id": video_id, "privacy_status": "unlisted"}
        LEDGER.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
        print(f"UPLOADED {item_id}: https://www.youtube.com/watch?v={video_id} (unlisted)")
        uploaded += 1

    print(f"SUMMARY: {uploaded} uploaded, {skipped} skipped")
    if uploaded == 0 and skipped == 0:
        print("No approved items found.")


if __name__ == "__main__":
    main()
