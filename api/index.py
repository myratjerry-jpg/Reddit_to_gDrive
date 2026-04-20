import os
import io
import re
import json
import requests
from flask import Flask, request, jsonify, Response
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

app = Flask(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RedditDriveSync/2.0)"
}

# ─── REDDIT POST FETCHER ──────────────────────────────────
def fetch_post(post_url):
    clean = post_url.split("?")[0].rstrip("/")
    json_url = clean + ".json"
    try:
        r = requests.get(json_url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            data = r.json()
            return data[0]["data"]["children"][0]["data"]
    except Exception as e:
        print(f"Failed to fetch post: {e}")
    return None

# ─── MEDIA EXTRACTOR (single file only, no galleries) ────
def extract_single_media(post):
    if not post:
        return None, None

    # Reddit video
    media = post.get("secure_media") or post.get("media")
    if media and isinstance(media, dict) and media.get("reddit_video"):
        url = media["reddit_video"].get("fallback_url", "").split("?")[0]
        if url:
            return url, "video/mp4"

    # Crosspost
    crossposts = post.get("crosspost_parent_list", [])
    if crossposts:
        return extract_single_media(crossposts[0])

    # Direct image/gif/video URL
    url = post.get("url", "")
    if url:
        lower = url.lower().split("?")[0]
        if lower.endswith((".jpg", ".jpeg")):
            return url, "image/jpeg"
        if lower.endswith(".png"):
            return url, "image/png"
        if lower.endswith(".gif"):
            return url, "image/gif"
        if lower.endswith(".webp"):
            return url, "image/webp"
        if lower.endswith(".mp4"):
            return url, "video/mp4"
        if "imgur.com" in url and "/a/" not in url:
            img_id = url.split("/")[-1].split(".")[0]
            return f"https://i.imgur.com/{img_id}.jpg", "image/jpeg"
        if "i.redd.it" in url:
            return url, "image/jpeg"

    # Text post — return as plain text
    selftext = post.get("selftext", "").strip()
    if selftext:
        content = (
            f"Title: {post.get('title','')}\n"
            f"Subreddit: r/{post.get('subreddit','')}\n"
            f"URL: https://reddit.com{post.get('permalink','')}\n"
            f"Score: {post.get('score', 0)}\n\n"
            f"{selftext}"
        )
        return content, "text/plain"

    # External link — save as text
    if url:
        content = (
            f"Title: {post.get('title','')}\n"
            f"Subreddit: r/{post.get('subreddit','')}\n"
            f"Link: {url}\n"
            f"Reddit: https://reddit.com{post.get('permalink','')}\n"
            f"Score: {post.get('score', 0)}\n"
        )
        return content, "text/plain"

    return None, None

# ─── /file ENDPOINT ───────────────────────────────────────
# IFTTT calls this URL directly in the "File URL" field.
# This endpoint fetches the Reddit post, resolves the media,
# downloads it, and streams the raw bytes back to IFTTT.
# IFTTT then uploads those bytes straight to Google Drive.
#
# Usage in IFTTT Drive action → File URL field:
#   https://yourapp.vercel.app/file?url={{PostURL}}
@app.route("/file", methods=["GET"])
def file_proxy():
    post_url = request.args.get("url", "").strip()
    if not post_url:
        return Response("Missing url parameter", status=400)

    print(f"Resolving: {post_url[:80]}")

    post = fetch_post(post_url)
    media_url, mime_type = extract_single_media(post)

    if not media_url:
        return Response("No media found", status=404)

    # Text content — return directly
    if mime_type == "text/plain":
        return Response(
            media_url,  # contains the text content
            mimetype="text/plain",
            headers={"Content-Disposition": "attachment; filename=post.txt"}
        )

    # Download the media and stream back to IFTTT
    try:
        r = requests.get(
            media_url,
            headers={**HEADERS, "Referer": "https://www.reddit.com/"},
            timeout=30
        )
        if r.status_code != 200:
            return Response(f"Failed to fetch media: HTTP {r.status_code}", status=502)

        # Pick a good filename extension
        ext_map = {
            "image/jpeg": "jpg", "image/png": "png",
            "image/gif": "gif", "image/webp": "webp",
            "video/mp4": "mp4", "text/plain": "txt"
        }
        ext      = ext_map.get(mime_type, "jpg")
        title    = (post or {}).get("title", "post")
        filename = re.sub(r'[\\/*?:"<>|]', "-", title)[:60].strip() + f".{ext}"

        return Response(
            r.content,
            mimetype=mime_type,
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    except Exception as e:
        print(f"Proxy error: {e}")
        return Response(f"Error: {e}", status=500)

# ─── HEALTH CHECK ─────────────────────────────────────────
@app.route("/", methods=["GET"])
def health():
    return jsonify({"status": "running", "service": "Reddit Drive Sync v3"}), 200

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
