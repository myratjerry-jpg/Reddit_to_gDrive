import json
import re
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RedditDriveSync/2.0)"
}

def fetch_post(post_url):
    clean = post_url.split("?")[0].rstrip("/")
    json_url = clean + ".json"
    try:
        req = urllib.request.Request(json_url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode())
            return data[0]["data"]["children"][0]["data"]
    except Exception as e:
        print(f"Failed to fetch post: {e}")
    return None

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

    # Direct URL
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

    # Text post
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

    # External link
    if url:
        content = (
            f"Title: {post.get('title','')}\n"
            f"Subreddit: r/{post.get('subreddit','')}\n"
            f"Link: {url}\n"
            f"Reddit: https://reddit.com{post.get('permalink','')}\n"
        )
        return content, "text/plain"

    return None, None

def download(url):
    try:
        req = urllib.request.Request(
            url,
            headers={**HEADERS, "Referer": "https://www.reddit.com/"}
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except Exception as e:
        print(f"Download error: {e}")
    return None

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        # Health check
        if parsed.path == "/" or not parsed.path.startswith("/file"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "running", "service": "Reddit Drive Sync v3"}).encode())
            return

        # /file?url=...
        url_list = params.get("url", [])
        if not url_list:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Missing url parameter")
            return

        post_url = url_list[0]
        print(f"Resolving: {post_url[:80]}")

        post = fetch_post(post_url)
        media_url, mime_type = extract_single_media(post)

        if not media_url:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"No media found")
            return

        # Text content
        if mime_type == "text/plain":
            body = media_url.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Disposition", "attachment; filename=post.txt")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # Download and stream media
        file_bytes = download(media_url)
        if not file_bytes:
            self.send_response(502)
            self.end_headers()
            self.wfile.write(b"Failed to download media")
            return

        ext_map = {
            "image/jpeg": "jpg", "image/png": "png",
            "image/gif": "gif", "image/webp": "webp", "video/mp4": "mp4"
        }
        ext = ext_map.get(mime_type, "jpg")
        title = (post or {}).get("title", "post")
        filename = re.sub(r'[\\/*?:"<>|]', "-", title)[:60].strip() + f".{ext}"

        self.send_response(200)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Disposition", f"attachment; filename={filename}")
        self.send_header("Content-Length", str(len(file_bytes)))
        self.end_headers()
        self.wfile.write(file_bytes)
