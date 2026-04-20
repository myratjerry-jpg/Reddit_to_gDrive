import json
import re
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

def fetch_post(post_url):
    clean = post_url.split("?")[0].rstrip("/")

    # Extract post ID from URL like /r/sub/comments/POSTID/title
    match = re.search(r'/comments/([a-z0-9]+)', clean, re.IGNORECASE)
    post_id = match.group(1) if match else None

    attempts = [
        clean + ".json",
        f"https://www.reddit.com/comments/{post_id}.json" if post_id else None,
        f"https://old.reddit.com/comments/{post_id}.json" if post_id else None,
        f"https://api.reddit.com/comments/{post_id}" if post_id else None,
    ]

    for url in attempts:
        if not url:
            continue
        print(f"Trying: {url}")
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read().decode()
                print(f"Got response ({len(raw)} bytes)")
                data = json.loads(raw)
                post = data[0]["data"]["children"][0]["data"]
                print(f"Post title: {post.get('title', 'N/A')[:60]}")
                return post
        except Exception as e:
            print(f"Failed {url}: {e}")
            continue

    return None

def extract_single_media(post):
    if not post:
        return None, None

    print(f"post_hint={post.get('post_hint')} | is_gallery={post.get('is_gallery')} | url={post.get('url','')[:80]}")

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

    # Reddit gallery — pick the first valid image
    if post.get("is_gallery") and post.get("media_metadata"):
        metadata = post["media_metadata"]
        gallery_data = post.get("gallery_data", {})
        items = gallery_data.get("items", [])
        ids = [item["media_id"] for item in items] if items else list(metadata.keys())
        for media_id in ids:
            item = metadata.get(media_id, {})
            if item.get("status") != "valid":
                continue
            mime = item.get("m", "image/jpeg")
            ext_map = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}
            ext = ext_map.get(mime, "jpg")
            img_url = f"https://i.redd.it/{media_id}.{ext}"
            return img_url, mime
        return None, None

    # Direct URL checks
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
            ext = url.lower().split(".")[-1]
            mime_map = {"png": "image/png", "gif": "image/gif", "webp": "image/webp"}
            return url, mime_map.get(ext, "image/jpeg")
        if "preview.redd.it" in url:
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

    # External link fallback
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

        if parsed.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "running", "service": "Reddit Drive Sync v5"}).encode())
            return

        if parsed.path.startswith("/debug"):
            url_list = params.get("url", [])
            if not url_list:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing url parameter")
                return
            post = fetch_post(url_list[0])
            if not post:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Could not fetch post - Reddit may be blocking this server IP"}).encode())
                return
            resolved_url, resolved_mime = extract_single_media(post)
            debug_info = {
                "title": post.get("title"),
                "subreddit": post.get("subreddit"),
                "url": post.get("url"),
                "post_hint": post.get("post_hint"),
                "is_gallery": post.get("is_gallery"),
                "has_media": bool(post.get("secure_media") or post.get("media")),
                "has_media_metadata": bool(post.get("media_metadata")),
                "gallery_item_count": len((post.get("gallery_data") or {}).get("items", [])),
                "selftext_length": len(post.get("selftext", "")),
                "resolved_url": resolved_url,
                "resolved_mime": resolved_mime,
            }
            body = json.dumps(debug_info, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if not parsed.path.startswith("/file"):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")
            return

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
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"No media found. Try /debug?url=... for details.")
            return

        if mime_type == "text/plain":
            body = media_url.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Disposition", "attachment; filename=post.txt")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        file_bytes = download(media_url)
        if not file_bytes:
            self.send_response(502)
            self.send_header("Content-Type", "text/plain")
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
