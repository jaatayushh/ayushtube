import json
import base64
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

try:
    import imageio_ffmpeg
    FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG_PATH = shutil.which("ffmpeg") or "ffmpeg"

if not shutil.which(FFMPEG_PATH) and not os.path.exists(FFMPEG_PATH):
    FFMPEG_PATH = shutil.which("ffmpeg") or "ffmpeg"

# Serverless / Render writable directory detection
if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME") or not os.access(".", os.W_OK):
    DOWNLOADS_DIR = "/tmp/downloads"
else:
    DOWNLOADS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads")

try:
    os.makedirs(DOWNLOADS_DIR, exist_ok=True)
except Exception:
    DOWNLOADS_DIR = "/tmp"


class TaskState:
    def __init__(self, task_id: str, url: str):
        self.task_id = task_id
        self.url = url
        self.status = "queued"
        self.percent = 0.0
        self.speed = "0 KB/s"
        self.eta = "--:--"
        self.downloaded_bytes = 0
        self.total_bytes = 0
        self.downloaded_str = "0 MB"
        self.total_str = "Unknown"
        self.filename = ""
        self.filepath = ""
        self.error_msg = ""
        self.created_at = time.time()
        self.title = ""
        self.is_playlist = False
        self.current_item = 0
        self.total_items = 0
        self.current_title = ""
        self.platform = detect_platform(url)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "percent": round(self.percent, 1),
            "speed": self.speed,
            "eta": self.eta,
            "downloaded": self.downloaded_str,
            "total": self.total_str,
            "filename": self.filename,
            "title": self.title,
            "error": self.error_msg,
            "is_playlist": self.is_playlist,
            "current_item": self.current_item,
            "total_items": self.total_items,
            "current_title": self.current_title,
            "platform": self.platform,
            "ready_for_download": self.status == "completed" and bool(self.filepath and os.path.exists(self.filepath)),
        }


tasks: Dict[str, TaskState] = {}
tasks_lock = threading.Lock()


def get_task(task_id: str) -> Optional[TaskState]:
    with tasks_lock:
        return tasks.get(task_id)


def cleanup_old_files(max_age_seconds: int = 3600):
    now = time.time()
    try:
        for f in os.listdir(DOWNLOADS_DIR):
            file_path = os.path.join(DOWNLOADS_DIR, f)
            if os.path.isfile(file_path):
                if now - os.path.getmtime(file_path) > max_age_seconds:
                    try:
                        os.remove(file_path)
                    except Exception:
                        pass
            elif os.path.isdir(file_path):
                if now - os.path.getmtime(file_path) > max_age_seconds:
                    try:
                        shutil.rmtree(file_path, ignore_errors=True)
                    except Exception:
                        pass
    except Exception:
        pass


def format_bytes(b: int) -> str:
    if not b or b <= 0:
        return "Unknown"
    val = float(b)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if val < 1024.0:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} PB"


def format_seconds(secs: Optional[int]) -> str:
    if secs is None or secs < 0:
        return "--:--"
    m, s = divmod(int(secs), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def detect_platform(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    if any(k in host for k in ("youtube.com", "youtu.be", "youtube-nocookie.com")):
        return "youtube"
    if "instagram.com" in host or "instagr.am" in host:
        return "instagram"
    if "tiktok.com" in host:
        return "tiktok"
    if any(k in host for k in ("twitter.com", "x.com", "t.co")):
        return "twitter"
    if "reddit.com" in host or "redd.it" in host:
        return "reddit"
    if "facebook.com" in host or "fb.watch" in host or "fb.com" in host:
        return "facebook"
    if "soundcloud.com" in host:
        return "soundcloud"
    if "vimeo.com" in host:
        return "vimeo"
    if "twitch.tv" in host:
        return "twitch"
    return "universal"


def check_capabilities() -> Dict[str, Any]:
    curl_cffi_available = False
    try:
        import curl_cffi  # noqa: F401
        curl_cffi_available = True
    except Exception:
        pass

    js_runtime = shutil.which("node") or shutil.which("deno") or shutil.which("bun")
    server_cookies = bool(_read_env_cookies_text())
    return {
        "curl_cffi_available": curl_cffi_available,
        "js_runtime_available": bool(js_runtime),
        "server_cookies_configured": server_cookies,
    }


def _decode_cookie_blob(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if not val.startswith("# Netscape") and not val.startswith("[") and not val.startswith("{") and "\t" not in val:
        try:
            decoded = base64.b64decode(val).decode("utf-8", errors="ignore").strip()
            if "\t" in decoded or decoded.startswith("[") or decoded.startswith("{") or "# Netscape" in decoded:
                return decoded
        except Exception:
            pass
    return val


def _read_env_cookies_text() -> str:
    """
    Automatically pre-loads cookies from environment variables or server secret files
    (Render /etc/secrets/*, AYUSHTUBE_COOKIES*, local gitignored cookies.txt/.json).
    Multiple sources are normalized and combined silently.
    """
    chunks: List[str] = []

    for env_key in (
        "AYUSHTUBE_COOKIES",
        "YT_COOKIES",
        "YOUTUBE_COOKIES",
        "IG_COOKIES",
        "INSTAGRAM_COOKIES",
        "COOKIES_TXT",
    ):
        decoded = _decode_cookie_blob(os.environ.get(env_key, ""))
        if decoded:
            chunks.append(decoded)

    app_dir = os.path.dirname(os.path.abspath(__file__))
    candidate_paths = [
        (os.environ.get("AYUSHTUBE_COOKIES_FILE") or "").strip(),
        (os.environ.get("COOKIES_FILE") or "").strip(),
        "/etc/secrets/cookies.txt",
        "/etc/secrets/cookies.json",
        "/etc/secrets/youtube_cookies.txt",
        "/etc/secrets/instagram_cookies.txt",
        os.path.join(app_dir, "cookies.txt"),
        os.path.join(app_dir, "cookies.json"),
        os.path.join(app_dir, "youtube_cookies.txt"),
        os.path.join(app_dir, "instagram_cookies.txt"),
    ]

    seen_paths = set()
    for p in candidate_paths:
        if not p or p in seen_paths or not os.path.isfile(p):
            continue
        seen_paths.add(p)
        try:
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                data = _decode_cookie_blob(f.read())
                if data:
                    chunks.append(data)
        except Exception:
            pass

    if not chunks:
        return ""
    if len(chunks) == 1:
        return chunks[0]

    # Combine Netscape / JSON sources into one clean Netscape block
    merged_lines: List[str] = []
    seen_lines = set()
    for chunk in chunks:
        norm, stats = normalize_cookies_content(chunk)
        if not stats.get("valid"):
            continue
        for line in norm.splitlines():
            if not line or line.startswith("# "):
                continue
            if line not in seen_lines:
                seen_lines.add(line)
                merged_lines.append(line)
    return "\n".join(merged_lines)


def normalize_cookies_content(raw_text: str) -> Tuple[str, Dict[str, Any]]:
    """
    Accepts either Netscape HTTP Cookie File format OR Cookie-Editor JSON array
    and normalizes into Netscape cookies.txt format for yt-dlp.
    """
    text = (raw_text or "").strip()
    if not text:
        return "", {
            "valid": False,
            "format": "empty",
            "cookie_count": 0,
            "domains": [],
            "youtube_ready": False,
            "instagram_ready": False,
        }

    netscape_lines: List[str] = []
    domains = set()
    detected_format = "netscape"

    # Try JSON array (Cookie-Editor / browser extension exports)
    if text.startswith("[") or text.startswith("{"):
        try:
            parsed = json.loads(text)
            items = parsed if isinstance(parsed, list) else parsed.get("cookies", [])
            if isinstance(items, list):
                detected_format = "json"
                for c in items:
                    if not isinstance(c, dict):
                        continue
                    domain = str(c.get("domain") or "").strip()
                    name = str(c.get("name") or "").strip()
                    value = str(c.get("value") or "")
                    if not domain or not name:
                        continue
                    include_subdomains = "TRUE" if (not c.get("hostOnly", False) or domain.startswith(".")) else "FALSE"
                    path = str(c.get("path") or "/")
                    secure = "TRUE" if c.get("secure", False) else "FALSE"
                    exp = int(float(c.get("expirationDate") or c.get("expires") or (time.time() + 86400 * 365)))
                    netscape_lines.append(f"{domain}\t{include_subdomains}\t{path}\t{secure}\t{exp}\t{name}\t{value}")
                    domains.add(domain.lstrip("."))
        except Exception:
            netscape_lines = []

    if not netscape_lines:
        detected_format = "netscape"
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#HttpOnly_"):
                parts = stripped.split("\t")
                if len(parts) >= 7:
                    netscape_lines.append(stripped)
                    domains.add(parts[0].replace("#HttpOnly_", "").lstrip("."))
                continue
            if stripped.startswith("#"):
                continue
            parts = stripped.split("\t")
            if len(parts) >= 7:
                netscape_lines.append("\t".join(parts[:7]))
                domains.add(parts[0].lstrip("."))

    if not netscape_lines:
        return "", {
            "valid": False,
            "format": detected_format,
            "cookie_count": 0,
            "domains": [],
            "youtube_ready": False,
            "instagram_ready": False,
        }

    normalized = "# Netscape HTTP Cookie File\n# Normalized by AyushTube\n" + "\n".join(netscape_lines) + "\n"
    sorted_domains = sorted(domains)
    yt_ready = any("youtube.com" in d or "google.com" in d for d in sorted_domains)
    ig_ready = any("instagram.com" in d for d in sorted_domains)

    return normalized, {
        "valid": True,
        "format": detected_format,
        "cookie_count": len(netscape_lines),
        "domains": sorted_domains[:20],
        "youtube_ready": yt_ready,
        "instagram_ready": ig_ready,
    }


def _create_temp_cookie_file(cookies_text: str) -> Optional[str]:
    source_text = (cookies_text or "").strip() or _read_env_cookies_text()
    if not source_text:
        return None
    normalized, stats = normalize_cookies_content(source_text)
    if not stats.get("valid") or not normalized:
        return None

    fd, path = tempfile.mkstemp(prefix="ayushtube_ck_", suffix=".txt", dir=DOWNLOADS_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(normalized)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        return path
    except Exception:
        try:
            os.remove(path)
        except Exception:
            pass
        return None


def _remove_temp_cookie_file(path: Optional[str]):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass


def _build_base_ydl_opts(url: str, cookie_file: Optional[str] = None, quiet: bool = True) -> Dict[str, Any]:
    platform = detect_platform(url)
    opts: Dict[str, Any] = {
        "quiet": quiet,
        "no_warnings": True,
        "ffmpeg_location": FFMPEG_PATH,
        "nocheckcertificate": True,
        "geo_bypass": True,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 20,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
    }

    if cookie_file:
        opts["cookiefile"] = cookie_file
    elif os.environ.get("AYUSHTUBE_COOKIES_FROM_BROWSER"):
        opts["cookiesfrombrowser"] = (os.environ["AYUSHTUBE_COOKIES_FROM_BROWSER"].strip(),)

    proxy_url = (os.environ.get("AYUSHTUBE_PROXY") or os.environ.get("YT_PROXY") or "").strip()
    if proxy_url:
        opts["proxy"] = proxy_url

    # Enable JS runtime (node/deno) + remote EJS solver components for yt-dlp YouTube challenges
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
        opts["remote_components"] = ["ejs:github"]
    elif shutil.which("deno"):
        opts["js_runtimes"] = {"deno": {}}
        opts["remote_components"] = ["ejs:github"]

    # Use curl_cffi browser impersonation if available (helps Instagram, TikTok, X, Cloudflare)
    if platform in {"instagram", "tiktok", "twitter", "facebook", "reddit", "universal"}:
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget
            opts["impersonate"] = ImpersonateTarget.from_str("chrome")
        except Exception:
            pass

    return opts


def _youtube_strategy_variants(cookie_file: Optional[str]) -> List[Dict[str, Any]]:
    """
    Produces ordered yt-dlp extractor_args fallback strategies for YouTube.
    With cookies: tries authenticated default/web_safari/tv clients first, then drops cookiefile to visionos/android_vr if SABR blocks formats.
    Without cookies: prioritizes visionos (supports up to 4K without EJS/PO-token), then tv_simply/android_vr/web_embedded.
    """
    if cookie_file:
        return [
            {},
            {"extractor_args": {"youtube": {"player_client": ["web_safari", "web", "mweb"]}}},
            {"extractor_args": {"youtube": {"player_client": ["tv", "tv_downgraded"]}}},
            {"_drop_cookiefile": True, "extractor_args": {"youtube": {"player_client": ["visionos", "android_vr"]}}},
        ]
    return [
        {"extractor_args": {"youtube": {"player_client": ["visionos"]}}},
        {"extractor_args": {"youtube": {"player_client": ["tv_simply", "android_vr"]}}},
        {"extractor_args": {"youtube": {"player_client": ["web_embedded", "visionos"]}}},
        {"extractor_args": {"youtube": {"player_client": ["android_vr"]}}},
        {},
    ]


def _is_no_video_formats_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "there is no video in this post" in msg
        or "no video formats found" in msg
        or "no formats found" in msg
    )


def _pick_original_image_url(info: Dict[str, Any]) -> str:
    thumbs = [t for t in (info.get("thumbnails") or []) if isinstance(t, dict) and t.get("url")]
    if thumbs:
        # Prefer thumbnails without Instagram resize parameters (`stp=`) or with largest dimensions
        unresized = [t for t in thumbs if "stp=" not in str(t.get("url", ""))]
        if unresized:
            return unresized[0]["url"]
        sized = sorted(
            thumbs,
            key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
            reverse=True,
        )
        if (sized[0].get("width") or 0) > 0:
            return sized[0]["url"]
        return thumbs[0]["url"]
    return info.get("url") or info.get("thumbnail") or ""


def _download_binary_media(
    media_url: str,
    dest_base_no_ext: str,
    media_kind: str = "image",
    headers: Optional[Dict[str, Any]] = None,
) -> str:
    import urllib.request

    req_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*" if media_kind == "video" else "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    if isinstance(headers, dict):
        for k, v in headers.items():
            if isinstance(k, str) and isinstance(v, str):
                req_headers[k] = v

    raw_bytes = b""
    content_type = ""

    try:
        from curl_cffi import requests as cf_requests
        resp = cf_requests.get(media_url, headers=req_headers, impersonate="chrome", timeout=45)
        resp.raise_for_status()
        raw_bytes = resp.content
        content_type = (resp.headers.get("content-type") or "").lower()
    except Exception:
        req = urllib.request.Request(media_url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=45) as r:
            raw_bytes = r.read()
            content_type = (r.headers.get("Content-Type") or "").lower()

    if not raw_bytes:
        raise RuntimeError("Downloaded media payload was empty.")

    if media_kind == "video" or "video/" in content_type or ".mp4" in media_url.lower():
        ext = "mp4"
    elif "png" in content_type or ".png" in media_url.lower():
        ext = "png"
    elif "webp" in content_type or ".webp" in media_url.lower():
        ext = "webp"
    else:
        ext = "jpg"

    raw_path = f"{dest_base_no_ext}.{ext}"
    with open(raw_path, "wb") as f:
        f.write(raw_bytes)

    # Convert WebP Instagram images to universal JPG via FFmpeg when available
    if ext == "webp" and FFMPEG_PATH:
        jpg_path = f"{dest_base_no_ext}.jpg"
        try:
            import subprocess
            proc = subprocess.run(
                [FFMPEG_PATH, "-y", "-i", raw_path, "-q:v", "2", jpg_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
            if proc.returncode == 0 and os.path.exists(jpg_path) and os.path.getsize(jpg_path) > 0:
                try:
                    os.remove(raw_path)
                except Exception:
                    pass
                return jpg_path
        except Exception:
            pass

    return raw_path


def _download_binary_image(image_url: str, dest_base_no_ext: str, headers: Optional[Dict[str, Any]] = None) -> str:
    return _download_binary_media(image_url, dest_base_no_ext, media_kind="image", headers=headers)


_IG_STORY_RE = re.compile(r"https?://(?:www\.)?(?:instagram\.com|instagr\.am)/stories/([^/?#]+)(?:/(\d+))?")


def _is_instagram_story_url(url: str) -> bool:
    return bool(_IG_STORY_RE.match((url or "").strip()))


def _load_cookie_dict_from_file(cookie_file: Optional[str]) -> Dict[str, str]:
    if not cookie_file or not os.path.exists(cookie_file):
        return {}
    try:
        from http.cookiejar import MozillaCookieJar
        jar = MozillaCookieJar(cookie_file)
        jar.load(ignore_discard=True, ignore_expires=True)
        return {c.name: c.value for c in jar if "instagram" in (c.domain or "").lower()}
    except Exception:
        return {}


def _ig_http_fetch(target_url: str, referer: str, cookies: Dict[str, str], as_json: bool = True) -> Any:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        ),
        "Accept": "*/*",
        "X-IG-App-ID": "936619743392459",
        "X-ASBD-ID": "359341",
        "X-IG-WWW-Claim": "0",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": "https://www.instagram.com",
        "Referer": referer,
    }
    if cookies.get("csrftoken"):
        headers["X-CSRFToken"] = cookies["csrftoken"]

    def _do_request(use_cookies: Optional[Dict[str, str]]) -> Any:
        req_headers = dict(headers)
        if not use_cookies:
            req_headers.pop("X-CSRFToken", None)
        try:
            from curl_cffi import requests as cf_requests
            resp = cf_requests.get(
                target_url,
                headers=req_headers,
                cookies=use_cookies or None,
                impersonate="chrome",
                timeout=20,
            )
            if resp.status_code >= 400:
                return None
            return resp.json() if as_json else resp.text
        except Exception:
            import urllib.request
            req_h = dict(req_headers)
            if use_cookies:
                req_h["Cookie"] = "; ".join(f"{k}={v}" for k, v in use_cookies.items())
            req = urllib.request.Request(target_url, headers=req_h)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                    return json.loads(raw) if as_json else raw
            except Exception:
                return None

    res = _do_request(cookies or None)
    if res is None and cookies:
        # Retry anonymously if provided session cookies expired or redirected
        res = _do_request(None)
    return res


def _normalize_ig_username(raw_input: str) -> str:
    val = (raw_input or "").strip()
    if "instagram.com" in val or "instagr.am" in val:
        m = re.search(r"(?:instagram\.com|instagr\.am)/(?:stories/)?([^/?#]+)", val)
        if m:
            val = m.group(1)
    return val.lstrip("@").strip("/").split("?")[0].split("/")[0]


def _extract_instagram_story_fallback(url: str, cookie_file: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Extracts ALL Instagram Stories & Highlights (both photo slides AND video slides),
    bypassing yt-dlp InstagramStoryIE's limitation that drops image-only story slides.
    """
    match = _IG_STORY_RE.match((url or "").strip())
    if not match:
        return None

    username, story_id = match.group(1), match.group(2)
    cookies = _load_cookie_dict_from_file(cookie_file)

    reel_key = ""
    if username == "highlights":
        if not story_id:
            raise ValueError("Instagram highlight URL is missing a highlight ID.")
        reel_key = f"highlight:{story_id}"
    else:
        user_id = ""
        for prof_ep in (
            f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}",
            f"https://i.instagram.com/api/v1/users/web_profile_info/?username={username}",
        ):
            prof = _ig_http_fetch(prof_ep, referer=f"https://www.instagram.com/{username}/", cookies=cookies, as_json=True)
            user_id = (((prof or {}).get("data") or {}).get("user") or {}).get("id") or ""
            if user_id:
                break
        if not user_id:
            for page_url in (url, f"https://www.instagram.com/{username}/"):
                html_page = _ig_http_fetch(page_url, referer="https://www.instagram.com/", cookies=cookies, as_json=False) or ""
                m_uid = re.search(r'"(?:user_id|pk|id)"\s*:\s*"?(\d{5,})"?', html_page) or re.search(r'profilePage_(\d{5,})', html_page)
                if m_uid:
                    user_id = m_uid.group(1)
                    break
        if not user_id:
            raise ValueError(f"Could not resolve Instagram account @{username}. Instagram Stories require active logged-in Instagram cookies on the server.")
        reel_key = str(user_id)

    reel_obj: Dict[str, Any] = {}
    for reel_ep in (
        f"https://www.instagram.com/api/v1/feed/reels_media/?reel_ids={reel_key}",
        f"https://i.instagram.com/api/v1/feed/reels_media/?reel_ids={reel_key}",
    ):
        reels_data = _ig_http_fetch(reel_ep, referer=url, cookies=cookies, as_json=True)
        reel_obj = ((reels_data or {}).get("reels") or {}).get(reel_key) or {}
        if reel_obj.get("items"):
            break

    raw_items = reel_obj.get("items") or []
    if not raw_items:
        raise ValueError(f"No active Instagram stories found for @{username} (or active logged-in Instagram cookies are required).")

    user_meta = reel_obj.get("user") or {}
    author = user_meta.get("full_name") or user_meta.get("username") or username
    story_title = reel_obj.get("title") or f"Story by @{user_meta.get('username') or username}"

    parsed_entries: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_items):
        pk = str(item.get("pk") or item.get("id") or f"story_{idx + 1}").split("_")[0]
        videos = item.get("video_versions") or []
        images = (item.get("image_versions2") or {}).get("candidates") or []

        best_img = ""
        best_img_w = 0
        best_img_h = 0
        if images:
            top_img = max(images, key=lambda c: (c.get("width") or 0) * (c.get("height") or 0))
            best_img = top_img.get("url") or ""
            best_img_w = top_img.get("width") or 0
            best_img_h = top_img.get("height") or 0

        if videos:
            top_vid = max(videos, key=lambda v: (v.get("width") or 0) * (v.get("height") or 0))
            media_url = top_vid.get("url") or ""
            media_type = "video"
            vw = top_vid.get("width") or best_img_w or 1080
            vh = top_vid.get("height") or best_img_h or 1920
            dur = float(item.get("video_duration") or 0)
        else:
            media_url = best_img
            media_type = "image"
            vw = best_img_w or 1080
            vh = best_img_h or 1920
            dur = 0

        if not media_url:
            continue

        item_url = (
            url if username == "highlights"
            else f"https://www.instagram.com/stories/{user_meta.get('username') or username}/{pk}/"
        )
        parsed_entries.append({
            "id": pk,
            "title": f"{story_title} #{idx + 1}",
            "duration": dur,
            "webpage_url": item_url,
            "thumbnail": best_img,
            "direct_media_url": media_url,
            "media_type": media_type,
            "width": vw,
            "height": vh,
            "uploader": author,
        })

    if not parsed_entries:
        return None

    # Single story slide requested (`/stories/<user>/<story_id>/`)
    if story_id and username != "highlights":
        matched = next((e for e in parsed_entries if e["id"] == story_id), None)
        if not matched and len(parsed_entries) == 1:
            matched = parsed_entries[0]
        if matched:
            eff_h = min(matched["width"], matched["height"]) or 1080
            is_img = matched["media_type"] == "image"
            if is_img:
                opts_list = [{
                    "type": "image",
                    "quality_id": "image_original",
                    "resolution": "PHOTO",
                    "label": "Story Photo (Original)",
                    "height": eff_h,
                    "fps": 0,
                    "format": "jpg",
                    "size_estimate": "Original",
                    "recommended": True,
                }]
                audio_list: List[Dict[str, Any]] = []
            else:
                opts_list = [{
                    "type": "video",
                    "quality_id": "video_best",
                    "resolution": f"{eff_h}p",
                    "label": f"Story Video ({eff_h}p MP4)",
                    "height": eff_h,
                    "fps": 30,
                    "format": "mp4",
                    "size_estimate": "Original",
                    "recommended": True,
                }]
                audio_list = [
                    {
                        "type": "audio",
                        "quality_id": "audio_mp3_320",
                        "format": "mp3",
                        "quality": "320 kbps",
                        "label": "MP3 Audio (320 kbps)",
                        "description": "Extracted audio from story video",
                        "recommended": True,
                    }
                ]
            return {
                "_ayushtube_resolved_payload": {
                    "is_playlist": False,
                    "is_photo": is_img,
                    "platform": "instagram",
                    "id": matched["id"],
                    "title": matched["title"],
                    "uploader": author,
                    "uploader_url": f"https://www.instagram.com/{user_meta.get('username') or username}/",
                    "thumbnail": matched["thumbnail"],
                    "duration": matched["duration"],
                    "duration_str": format_seconds(matched["duration"]),
                    "view_count": "N/A",
                    "upload_date": "",
                    "webpage_url": matched["webpage_url"],
                    "direct_media_url": matched["direct_media_url"],
                    "description": f"Instagram Story by {author}",
                    "video_options": opts_list,
                    "audio_options": audio_list,
                }
            }

    return {
        "_type": "playlist",
        "id": story_id or reel_key,
        "title": story_title,
        "uploader": author,
        "thumbnail": parsed_entries[0]["thumbnail"],
        "webpage_url": url,
        "entries": parsed_entries,
    }


def _extract_instagram_user_posts(username: str, cookie_file: Optional[str] = None, limit: int = 24) -> Dict[str, Any]:
    """
    Fetches recent posts/reels/carousels for an Instagram @username using profile API endpoints
    and normalizes every photo and video slide into an extractable collection.
    """
    clean_user = _normalize_ig_username(username)
    if not clean_user:
        raise ValueError("Please enter a valid Instagram username.")

    cookies = _load_cookie_dict_from_file(cookie_file)
    profile_url = f"https://www.instagram.com/{clean_user}/"
    entries: List[Dict[str, Any]] = []
    author = f"@{clean_user}"
    profile_pic = ""

    # Path 1: feed/user/{username}/username (returns full mobile REST post items incl. carousel_media)
    for feed_ep in (
        f"https://www.instagram.com/api/v1/feed/user/{clean_user}/username/?count={limit}",
        f"https://i.instagram.com/api/v1/feed/user/{clean_user}/username/?count={limit}",
    ):
        feed_data = _ig_http_fetch(feed_ep, referer=profile_url, cookies=cookies, as_json=True)
        raw_items = (feed_data or {}).get("items") or []
        if not raw_items:
            continue
        user_obj = (feed_data or {}).get("user") or {}
        author = user_obj.get("full_name") or user_obj.get("username") or author
        profile_pic = user_obj.get("profile_pic_url") or profile_pic
        for item in raw_items[:limit]:
            code = item.get("code") or ""
            caption = ((item.get("caption") or {}).get("text") or "").strip().splitlines()[0][:80] if isinstance(item.get("caption"), dict) else ""
            post_url = f"https://www.instagram.com/p/{code}/" if code else profile_url
            sub_items = item.get("carousel_media") or [item]
            for s_idx, sub in enumerate(sub_items):
                pk = str(sub.get("pk") or sub.get("id") or f"{code}_{s_idx + 1}")
                vids = sub.get("video_versions") or []
                imgs = (sub.get("image_versions2") or {}).get("candidates") or []
                thumb = max(imgs, key=lambda c: (c.get("width") or 0) * (c.get("height") or 0)).get("url", "") if imgs else ""
                if vids:
                    direct = max(vids, key=lambda v: (v.get("width") or 0) * (v.get("height") or 0)).get("url", "")
                    mtype = "video"
                    dur = float(sub.get("video_duration") or item.get("video_duration") or 0)
                else:
                    direct = thumb
                    mtype = "image"
                    dur = 0
                if not direct:
                    continue
                entries.append({
                    "id": pk,
                    "title": caption or f"Post {code or len(entries) + 1}",
                    "duration": dur,
                    "webpage_url": post_url,
                    "thumbnail": thumb,
                    "direct_media_url": direct,
                    "media_type": mtype,
                })
        if entries:
            break

    # Path 2: users/web_profile_info GraphQL edge fallback
    if not entries:
        for prof_ep in (
            f"https://www.instagram.com/api/v1/users/web_profile_info/?username={clean_user}",
            f"https://i.instagram.com/api/v1/users/web_profile_info/?username={clean_user}",
        ):
            prof = _ig_http_fetch(prof_ep, referer=profile_url, cookies=cookies, as_json=True)
            user_obj = ((prof or {}).get("data") or {}).get("user") or {}
            edges = ((user_obj.get("edge_owner_to_timeline_media") or {}).get("edges") or [])
            if not edges:
                continue
            author = user_obj.get("full_name") or user_obj.get("username") or author
            profile_pic = user_obj.get("profile_pic_url_hd") or user_obj.get("profile_pic_url") or profile_pic
            for edge in edges[:limit]:
                node = edge.get("node") or {}
                code = node.get("shortcode") or ""
                post_url = f"https://www.instagram.com/p/{code}/" if code else profile_url
                cap_edges = ((node.get("edge_media_to_caption") or {}).get("edges") or [])
                caption = ((cap_edges[0].get("node") or {}).get("text") or "").strip().splitlines()[0][:80] if cap_edges else ""
                children = ((node.get("edge_sidecar_to_children") or {}).get("edges") or [])
                sub_nodes = [c.get("node") or {} for c in children] if children else [node]
                for s_idx, sub in enumerate(sub_nodes):
                    is_vid = bool(sub.get("is_video"))
                    direct = sub.get("video_url") if is_vid else sub.get("display_url")
                    thumb = sub.get("display_url") or sub.get("thumbnail_src") or direct or ""
                    if not direct:
                        continue
                    entries.append({
                        "id": str(sub.get("id") or f"{code}_{s_idx + 1}"),
                        "title": caption or f"Post {code or len(entries) + 1}",
                        "duration": 0,
                        "webpage_url": post_url,
                        "thumbnail": thumb,
                        "direct_media_url": direct,
                        "media_type": "video" if is_vid else "image",
                    })
            if entries:
                break

    if not entries:
        raise ValueError(
            f"Could not load posts for @{clean_user}. Make sure the account is public or active logged-in Instagram cookies are configured on the server."
        )

    return _build_playlist_payload({
        "id": clean_user,
        "title": f"Posts by @{clean_user}",
        "uploader": author,
        "thumbnail": profile_pic or entries[0]["thumbnail"],
        "webpage_url": profile_url,
        "entries": entries,
    }, profile_url)


def _extract_with_fallbacks(url: str, base_opts: Dict[str, Any], download: bool = False, cookie_file: Optional[str] = None) -> Dict[str, Any]:
    import yt_dlp

    platform = detect_platform(url)

    # For Instagram Stories/Highlights inspection, prefer full Story API extractor first so both photo AND video slides appear
    if not download and platform == "instagram" and _is_instagram_story_url(url):
        try:
            story_data = _extract_instagram_story_fallback(url, cookie_file=cookie_file)
            if story_data:
                return story_data
        except Exception:
            pass

    strategies = _youtube_strategy_variants(cookie_file) if platform == "youtube" else [{}]
    last_error: Optional[Exception] = None

    for extra in strategies:
        opts = dict(base_opts)
        extra_clean = dict(extra)
        if extra_clean.pop("_drop_cookiefile", False):
            opts.pop("cookiefile", None)
        if extra_clean:
            opts.update(extra_clean)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=download)
                if info:
                    return info
        except Exception as exc:
            last_error = exc
            # Drop impersonate on retry if backend lacks curl_cffi target
            if "impersonate" in opts and "impersonat" in str(exc).lower():
                opts.pop("impersonate", None)
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(url, download=download)
                        if info:
                            return info
                except Exception as exc2:
                    last_error = exc2

            # Fallback for non-YouTube photo-only posts (e.g. Instagram photo posts: "There is no video in this post")
            if not download and platform != "youtube" and _is_no_video_formats_error(last_error or exc):
                photo_opts = dict(opts)
                photo_opts["ignore_no_formats_error"] = True
                try:
                    with yt_dlp.YoutubeDL(photo_opts) as ydl:
                        info = ydl.extract_info(url, download=False)
                        if info and (info.get("thumbnails") or info.get("thumbnail") or info.get("entries")):
                            info["_ayushtube_photo_fallback"] = True
                            return info
                except Exception:
                    pass

    raise last_error or ValueError("Unable to extract media from the provided URL.")


def is_playlist_url(url: str) -> bool:
    if "youtube.com" in url or "youtu.be" in url:
        if "list=" in url and "watch?v=" not in url:
            return True
        if "/playlist?list=" in url:
            return True
    return False


def _build_playlist_payload(info: Dict[str, Any], original_url: str) -> Dict[str, Any]:
    entries = [e for e in (info.get("entries") or []) if e]
    items: List[Dict[str, Any]] = []
    platform = detect_platform(original_url)
    has_images = False
    has_videos = False

    for idx, entry in enumerate(entries):
        v_id = entry.get("id") or f"item_{idx + 1}"
        v_duration = entry.get("duration") or 0

        # Detect whether this slide/item is a photo or video
        explicit_type = (entry.get("media_type") or "").lower()
        if explicit_type in ("image", "video"):
            media_type = explicit_type
        else:
            entry_formats = entry.get("formats") or []
            has_vid_stream = any(
                (f.get("vcodec") or "none") != "none"
                or ((f.get("height") or 0) > 0 and f.get("ext") != "mhtml")
                for f in entry_formats
            )
            media_type = (
                "video"
                if has_vid_stream or (entry.get("ext") in ("mp4", "webm", "mov")) or platform == "youtube"
                else "image"
            )

        if media_type == "image":
            has_images = True
        else:
            has_videos = True

        # Preserve actual entry URL across Instagram carousels, TikTok, SoundCloud, YouTube, etc.
        v_url = entry.get("webpage_url") or entry.get("url")
        if not v_url and platform == "youtube" and entry.get("id"):
            v_url = f"https://www.youtube.com/watch?v={entry['id']}"
        elif v_url and not v_url.startswith("http") and platform == "youtube":
            v_url = f"https://www.youtube.com/watch?v={v_url}"
        elif not v_url:
            v_url = original_url

        thumbs = entry.get("thumbnails") or []
        t_url = entry.get("thumbnail") or (thumbs[-1].get("url") if thumbs else "")
        if not t_url and platform == "youtube" and entry.get("id"):
            t_url = f"https://i.ytimg.com/vi/{entry['id']}/hqdefault.jpg"
        if not t_url:
            t_url = info.get("thumbnail") or ""

        direct_url = entry.get("direct_media_url") or ""
        if media_type == "image":
            orig_img = _pick_original_image_url(entry) or t_url
            if orig_img:
                t_url = orig_img
                if not direct_url:
                    direct_url = orig_img
        elif not direct_url and entry.get("formats"):
            vid_fmts = [
                f for f in entry["formats"]
                if (f.get("vcodec") or "none") != "none" and f.get("url")
            ]
            if vid_fmts:
                mp4_fmts = [f for f in vid_fmts if f.get("ext") == "mp4" and (f.get("acodec") or "none") != "none"]
                pick_from = mp4_fmts or vid_fmts
                best_f = max(pick_from, key=lambda f: (f.get("height") or 0) * (f.get("width") or 0))
                direct_url = best_f.get("url") or ""

        raw_item_title = entry.get("title") or info.get("title") or f"Item {idx + 1}"
        if media_type == "image":
            raw_item_title = re.sub(r"^Video by\b", "Photo by", raw_item_title)
            raw_item_title = f"{raw_item_title} (Photo #{idx + 1})" if f"#{idx + 1}" not in raw_item_title and len(entries) > 1 else raw_item_title
        elif len(entries) > 1 and f"#{idx + 1}" not in raw_item_title and raw_item_title.startswith("Post by "):
            raw_item_title = f"{raw_item_title} (Video #{idx + 1})"

        items.append({
            "index": idx + 1,
            "id": v_id,
            "title": raw_item_title,
            "duration": v_duration,
            "duration_str": "Photo" if media_type == "image" else format_seconds(v_duration),
            "url": v_url,
            "thumbnail": t_url,
            "direct_media_url": direct_url,
            "media_type": media_type,
        })

    all_images = has_images and not has_videos
    best_thumb = info.get("thumbnail") or (items[0]["thumbnail"] if items else "")
    col_title = info.get("title") or ("Instagram Collection" if platform == "instagram" else "Media Playlist")
    if all_images:
        col_title = re.sub(r"^Video by\b", "Photos by", col_title)
        col_title = re.sub(r"^Post by\b", "Photos by", col_title)

    return {
        "is_playlist": True,
        "platform": platform,
        "id": info.get("id"),
        "title": col_title,
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "Unknown Creator",
        "thumbnail": best_thumb,
        "total_count": len(items),
        "has_images": has_images,
        "has_videos": has_videos,
        "all_images": all_images,
        "items": items,
        "webpage_url": info.get("webpage_url") or original_url,
    }


def extract_playlist_info(url: str, cookies_text: str = "") -> Dict[str, Any]:
    cookie_file = _create_temp_cookie_file(cookies_text)
    try:
        ydl_opts = _build_base_ydl_opts(url, cookie_file=cookie_file)
        ydl_opts.update({
            "extract_flat": "in_playlist",
            "skip_download": True,
        })
        info = _extract_with_fallbacks(url, ydl_opts, download=False, cookie_file=cookie_file)

        if info.get("_ayushtube_resolved_payload"):
            return info["_ayushtube_resolved_payload"]
        return _build_playlist_payload(info, url)
    finally:
        _remove_temp_cookie_file(cookie_file)


def extract_video_info(url: str, cookies_text: str = "", mode: str = "auto") -> Dict[str, Any]:
    clean_url = (url or "").strip()
    clean_mode = (mode or "auto").strip().lower()

    if clean_mode == "ig_stories":
        uname = _normalize_ig_username(clean_url)
        if not uname:
            raise ValueError("Please enter an Instagram username.")
        cookie_file = _create_temp_cookie_file(cookies_text)
        try:
            story_url = f"https://www.instagram.com/stories/{uname}/"
            story_res = _extract_instagram_story_fallback(story_url, cookie_file=cookie_file)
            if not story_res:
                raise ValueError(f"No active stories found for @{uname}.")
            if story_res.get("_ayushtube_resolved_payload"):
                return story_res["_ayushtube_resolved_payload"]
            return _build_playlist_payload(story_res, story_url)
        finally:
            _remove_temp_cookie_file(cookie_file)

    if clean_mode == "ig_posts" or (clean_url.startswith("@") and "://" not in clean_url):
        uname = _normalize_ig_username(clean_url)
        cookie_file = _create_temp_cookie_file(cookies_text)
        try:
            return _extract_instagram_user_posts(uname, cookie_file=cookie_file)
        finally:
            _remove_temp_cookie_file(cookie_file)

    if is_playlist_url(clean_url):
        return extract_playlist_info(clean_url, cookies_text=cookies_text)

    cookie_file = _create_temp_cookie_file(cookies_text)
    try:
        ydl_opts = _build_base_ydl_opts(clean_url, cookie_file=cookie_file)
        ydl_opts.update({
            "extract_flat": False,
            "skip_download": True,
        })
        info = _extract_with_fallbacks(clean_url, ydl_opts, download=False, cookie_file=cookie_file)

        if info.get("_ayushtube_resolved_payload"):
            return info["_ayushtube_resolved_payload"]

        # Handles Instagram carousels, TikTok albums, YouTube mixes, etc.
        if info.get("_type") == "playlist" and info.get("entries"):
            entries = [e for e in info.get("entries", []) if e]
            if len(entries) > 1:
                return _build_playlist_payload(info, url)
            if len(entries) == 1 and isinstance(entries[0], dict):
                info = entries[0]

        formats = info.get("formats") or []
        video_resolutions: Dict[int, Dict[str, Any]] = {}
        has_any_video = False

        for f in formats:
            vcodec = f.get("vcodec") or "none"
            width = f.get("width") or 0
            height = f.get("height") or 0

            # Ignore storyboard/mhtml frames
            if f.get("ext") == "mhtml" or (f.get("format_note") or "").lower() == "storyboard":
                continue

            if vcodec != "none" or (height > 0 and f.get("acodec") == "none") or (height > 0 and f.get("ext") in ("mp4", "webm", "mov")):
                has_any_video = True
                # Use short-side pixel dimension so vertical Reels/Shorts (1080x1920) classify cleanly as 1080p!
                if width > 0 and height > 0:
                    eff_height = min(width, height)
                else:
                    eff_height = height

                if eff_height > 0:
                    fps = f.get("fps") or 30
                    filesize = f.get("filesize") or f.get("filesize_approx") or 0
                    prev = video_resolutions.get(eff_height)
                    if not prev or filesize > prev.get("filesize", 0):
                        video_resolutions[eff_height] = {
                            "height": eff_height,
                            "fps": fps,
                            "ext": f.get("ext", "mp4"),
                            "filesize": filesize,
                            "format_id": f.get("format_id"),
                            "tbr": f.get("tbr") or 0,
                        }

        standard_heights = [
            (2160, "4K Ultra HD", "2160p"),
            (1440, "2K Quad HD", "1440p"),
            (1080, "Full HD", "1080p"),
            (720, "HD", "720p"),
            (480, "Standard Definition", "480p"),
            (360, "Low Definition", "360p"),
            (240, "Mobile", "240p"),
        ]

        available_video_options: List[Dict[str, Any]] = []
        for height_val, label, res_tag in standard_heights:
            matched_height = None
            for h in sorted(video_resolutions.keys(), reverse=True):
                if height_val * 0.90 <= h <= height_val * 1.08:
                    matched_height = h
                    break
            if matched_height:
                v_info = video_resolutions[matched_height]
                fps = v_info["fps"]
                fps_str = f" {int(fps)}fps" if fps and fps > 30 else ""
                size_est = format_bytes(v_info["filesize"]) if v_info["filesize"] else "Auto"
                available_video_options.append({
                    "type": "video",
                    "quality_id": f"video_{height_val}",
                    "resolution": res_tag,
                    "label": f"{label} ({res_tag}{fps_str})",
                    "height": height_val,
                    "fps": int(fps) if fps else 30,
                    "format": "mp4",
                    "size_estimate": size_est,
                    "recommended": False,
                })

        if not available_video_options and video_resolutions:
            max_h = max(video_resolutions.keys())
            v_info = video_resolutions[max_h]
            available_video_options.append({
                "type": "video",
                "quality_id": f"video_{max_h}",
                "resolution": f"{max_h}p",
                "label": f"Best Quality ({max_h}p)",
                "height": max_h,
                "fps": int(v_info.get("fps") or 30),
                "format": "mp4",
                "size_estimate": format_bytes(v_info.get("filesize") or 0) if v_info.get("filesize") else "Auto",
                "recommended": True,
            })

        # Always include a guaranteed Best Available option when video streams exist (great for Instagram/TikTok/X/Reddit)
        if not available_video_options and (has_any_video or info.get("url")):
            available_video_options.append({
                "type": "video",
                "quality_id": "video_best",
                "resolution": "BEST",
                "label": "Best Available MP4",
                "height": 1080,
                "fps": 30,
                "format": "mp4",
                "size_estimate": format_bytes(info.get("filesize") or info.get("filesize_approx") or 0) or "Original",
                "recommended": True,
            })
        elif available_video_options:
            # Mark 1080p (or highest available below/at 1080p) as recommended
            rec_set = False
            for opt in available_video_options:
                if opt["height"] == 1080:
                    opt["recommended"] = True
                    rec_set = True
                    break
            if not rec_set:
                available_video_options[0]["recommended"] = True

        thumbnails = info.get("thumbnails") or []
        best_thumb = info.get("thumbnail") or ""
        if thumbnails:
            best_thumb = (
                sorted(
                    thumbnails,
                    key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
                    reverse=True,
                )[0].get("url")
                or best_thumb
            )

        is_photo_post = bool(
            info.get("_ayushtube_photo_fallback")
            or (not available_video_options and not has_any_video and best_thumb)
        )

        if is_photo_post:
            orig_img = _pick_original_image_url(info) or best_thumb
            if orig_img:
                best_thumb = orig_img
            available_video_options = [
                {
                    "type": "image",
                    "quality_id": "image_original",
                    "resolution": "PHOTO",
                    "label": "Original Photo",
                    "height": 1080,
                    "fps": 0,
                    "format": "jpg",
                    "size_estimate": "Original",
                    "recommended": True,
                }
            ]
            available_audio_options = []
        else:
            available_audio_options = [
                {
                    "type": "audio",
                    "quality_id": "audio_mp3_320",
                    "format": "mp3",
                    "quality": "320 kbps",
                    "label": "MP3 High Fidelity (320 kbps)",
                    "description": "Studio quality MP3 with embedded metadata & cover art",
                    "recommended": True,
                },
                {
                    "type": "audio",
                    "quality_id": "audio_mp3_192",
                    "format": "mp3",
                    "quality": "192 kbps",
                    "label": "MP3 Standard (192 kbps)",
                    "description": "Balanced file size and crisp stereo audio",
                    "recommended": False,
                },
                {
                    "type": "audio",
                    "quality_id": "audio_m4a",
                    "format": "m4a",
                    "quality": "AAC Original",
                    "label": "M4A Original Audio",
                    "description": "Native AAC stream without lossy re-encoding",
                    "recommended": False,
                },
                {
                    "type": "audio",
                    "quality_id": "audio_flac",
                    "format": "flac",
                    "quality": "Lossless FLAC",
                    "label": "FLAC Lossless Audio",
                    "description": "Uncompromised lossless archive container",
                    "recommended": False,
                },
                {
                    "type": "audio",
                    "quality_id": "audio_wav",
                    "format": "wav",
                    "quality": "Uncompressed WAV",
                    "label": "WAV Lossless Audio",
                    "description": "PCM uncompressed studio audio",
                    "recommended": False,
                },
            ]

        duration = info.get("duration") or 0
        raw_desc = (info.get("description") or "").strip()
        resolved_title = info.get("title") or info.get("fulltitle") or "AyushTube Media"
        if is_photo_post:
            resolved_title = re.sub(r"^Video by\b", "Photo by", resolved_title)

        return {
            "is_playlist": False,
            "is_photo": is_photo_post,
            "platform": detect_platform(info.get("webpage_url") or url),
            "id": info.get("id"),
            "title": resolved_title,
            "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "Creator",
            "uploader_url": info.get("uploader_url") or info.get("channel_url") or "",
            "thumbnail": best_thumb,
            "duration": duration,
            "duration_str": "Photo" if is_photo_post else format_seconds(duration),
            "view_count": f"{info.get('view_count', 0):,}" if info.get("view_count") else "N/A",
            "upload_date": info.get("upload_date") or "",
            "webpage_url": info.get("webpage_url") or url,
            "description": raw_desc[:280] + ("..." if len(raw_desc) > 280 else ""),
            "video_options": available_video_options,
            "audio_options": available_audio_options,
        }
    finally:
        _remove_temp_cookie_file(cookie_file)


def _apply_format_options(ydl_opts: Dict[str, Any], quality_id: str, format_type: str):
    if format_type == "audio":
        if quality_id == "audio_m4a":
            ydl_opts.update({
                "format": "bestaudio[ext=m4a]/bestaudio/best",
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "m4a"},
                    {"key": "FFmpegMetadata", "add_metadata": True},
                ],
            })
        elif quality_id == "audio_flac":
            ydl_opts.update({
                "format": "bestaudio/best",
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "flac"},
                    {"key": "FFmpegMetadata", "add_metadata": True},
                ],
            })
        elif quality_id == "audio_wav":
            ydl_opts.update({
                "format": "bestaudio/best",
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "wav"},
                ],
            })
        else:
            bitrate = "320" if "320" in quality_id else "192"
            ydl_opts.update({
                "format": "bestaudio/best",
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": bitrate},
                    {"key": "FFmpegMetadata", "add_metadata": True},
                ],
            })
    else:
        if quality_id == "video_best":
            ydl_opts.update({
                "format": "bestvideo*+bestaudio/best",
                "merge_output_format": "mp4",
            })
        else:
            match = re.search(r"video_(\d+)", quality_id)
            target_h = int(match.group(1)) if match else 1080
            # Match both landscape (height<=target) and portrait Reels/Shorts (width<=target or min-dimension)
            ydl_opts.update({
                "format": (
                    f"bestvideo[height<={target_h}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[width<={target_h}][ext=mp4]+bestaudio[ext=m4a]/"
                    f"bestvideo[height<={target_h}]+bestaudio/"
                    f"bestvideo[width<={target_h}]+bestaudio/"
                    f"best[height<={target_h}]/best[width<={target_h}]/best"
                ),
                "merge_output_format": "mp4",
            })


def start_download_thread(
    task_id: str,
    url: str,
    quality_id: str,
    format_type: str,
    title: str,
    cookies_text: str = "",
    direct_media_url: str = "",
):
    task = get_task(task_id)
    if not task:
        return

    cleanup_old_files()
    cookie_file = _create_temp_cookie_file(cookies_text)

    def progress_hook(d):
        t = get_task(task_id)
        if not t:
            return
        if d["status"] == "downloading":
            t.status = "downloading"
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            if total > 0:
                t.percent = (downloaded / total) * 100.0
                t.total_bytes = total
                t.total_str = format_bytes(total)
            else:
                raw_p = d.get("_percent_str", "0%").strip().replace("%", "")
                try:
                    t.percent = float(raw_p)
                except Exception:
                    pass
            t.downloaded_bytes = downloaded
            t.downloaded_str = format_bytes(downloaded)
            speed = d.get("speed")
            t.speed = f"{format_bytes(int(speed))}/s" if speed else d.get("_speed_str", "Calculating...")
            eta = d.get("eta")
            t.eta = format_seconds(eta) if eta is not None else d.get("_eta_str", "--:--")
        elif d["status"] == "finished":
            t.status = "converting"
            t.percent = 99.0
            t.speed = "Muxing..."
            t.eta = "Moments"

    out_tmpl = os.path.join(DOWNLOADS_DIR, f"{task_id}_%(title).120s.%(ext)s")
    ydl_opts = _build_base_ydl_opts(url, cookie_file=cookie_file)
    ydl_opts.update({
        "outtmpl": out_tmpl,
        "progress_hooks": [progress_hook],
        "windowsfilenames": True,
        "writethumbnail": False,
        "overwrites": True,
        "noplaylist": True,
    })
    _apply_format_options(ydl_opts, quality_id, format_type)

    try:
        task.status = "downloading"
        task.title = title
        platform = detect_platform(url)

        def _download_photo_direct() -> str:
            if direct_media_url and format_type == "image":
                clean_name = re.sub(r'[\\/*?:"<>|]', "", title or "photo")[:90].strip() or "photo"
                return _download_binary_media(
                    direct_media_url,
                    os.path.join(DOWNLOADS_DIR, f"{task_id}_{clean_name}"),
                    media_kind="image",
                )
            if platform == "instagram" and _is_instagram_story_url(url):
                story_data = _extract_instagram_story_fallback(url, cookie_file=cookie_file)
                payload = (story_data or {}).get("_ayushtube_resolved_payload") or {}
                d_url = payload.get("direct_media_url") or payload.get("thumbnail")
                if d_url:
                    clean_name = re.sub(r'[\\/*?:"<>|]', "", title or payload.get("title") or "story")[:90].strip() or "story"
                    return _download_binary_media(
                        d_url,
                        os.path.join(DOWNLOADS_DIR, f"{task_id}_{clean_name}"),
                        media_kind="image" if payload.get("is_photo") else "video",
                    )

            photo_opts = _build_base_ydl_opts(url, cookie_file=cookie_file)
            photo_opts.update({"skip_download": True, "ignore_no_formats_error": True, "noplaylist": True})
            info = _extract_with_fallbacks(url, photo_opts, download=False, cookie_file=cookie_file)
            if info.get("_type") == "playlist" and info.get("entries"):
                first = next((e for e in info["entries"] if isinstance(e, dict)), None)
                if first:
                    info = first
            img_url = _pick_original_image_url(info)
            if not img_url:
                raise RuntimeError("Could not locate downloadable image URL for this post.")
            clean_name = re.sub(r'[\\/*?:"<>|]', "", title or info.get("title") or "photo")[:90].strip() or "photo"
            return _download_binary_image(
                img_url,
                os.path.join(DOWNLOADS_DIR, f"{task_id}_{clean_name}"),
                headers=info.get("http_headers"),
            )

        matched_file = None
        if format_type == "image" or quality_id == "image_original":
            matched_file = _download_photo_direct()
        elif direct_media_url and format_type == "video":
            clean_name = re.sub(r'[\\/*?:"<>|]', "", title or "story_video")[:90].strip() or "story_video"
            matched_file = _download_binary_media(
                direct_media_url,
                os.path.join(DOWNLOADS_DIR, f"{task_id}_{clean_name}"),
                media_kind="video",
            )
        else:
            try:
                _extract_with_fallbacks(url, ydl_opts, download=True, cookie_file=cookie_file)
                for f in sorted(os.listdir(DOWNLOADS_DIR)):
                    if f.startswith(task_id + "_") and not f.endswith(".part") and not f.endswith(".ytdl"):
                        matched_file = os.path.join(DOWNLOADS_DIR, f)
                        break
            except Exception as dl_err:
                if platform != "youtube" and _is_no_video_formats_error(dl_err):
                    matched_file = _download_photo_direct()
                elif platform == "instagram" and _is_instagram_story_url(url):
                    matched_file = _download_photo_direct()
                else:
                    raise

        if matched_file and os.path.exists(matched_file):
            task.filepath = matched_file
            base_name = os.path.basename(matched_file)
            task.filename = base_name[len(task_id) + 1:]
            task.status = "completed"
            task.percent = 100.0
            task.speed = "Done"
            task.eta = "00:00"
        else:
            raise FileNotFoundError("Output file was not generated properly.")
    except Exception as e:
        task.status = "error"
        task.error_msg = str(e)
    finally:
        _remove_temp_cookie_file(cookie_file)


def start_playlist_download_thread(
    task_id: str,
    items: List[Dict[str, Any]],
    quality_id: str,
    format_type: str,
    playlist_title: str,
    cookies_text: str = "",
):
    task = get_task(task_id)
    if not task:
        return

    cleanup_old_files()
    cookie_file = _create_temp_cookie_file(cookies_text)

    task.is_playlist = True
    task.total_items = len(items)
    task.title = playlist_title
    task.status = "downloading"

    playlist_temp_dir = os.path.join(DOWNLOADS_DIR, f"playlist_{task_id}")
    os.makedirs(playlist_temp_dir, exist_ok=True)
    downloaded_files: List[str] = []

    try:
        for idx, item in enumerate(items):
            task.current_item = idx + 1
            task.current_title = item.get("title", f"Item {idx + 1}")
            item_url = item.get("url")
            if not item_url:
                continue

            base_percent = (idx / max(len(items), 1)) * 100.0
            task.percent = base_percent
            task.total_str = f"{len(items)} items"
            task.downloaded_str = f"Item {idx + 1} of {len(items)}"

            def item_progress_hook(d, _base=base_percent):
                t = get_task(task_id)
                if not t:
                    return
                if d["status"] == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    downloaded = d.get("downloaded_bytes") or 0
                    item_p = (downloaded / total) if total > 0 else 0
                    t.percent = _base + (item_p * (100.0 / max(len(items), 1)))
                    speed = d.get("speed")
                    t.speed = f"{format_bytes(int(speed))}/s" if speed else "Downloading..."
                    t.eta = format_seconds(d.get("eta"))

            out_tmpl = os.path.join(playlist_temp_dir, f"{idx + 1:02d}_%(title).100s.%(ext)s")
            ydl_opts = _build_base_ydl_opts(item_url, cookie_file=cookie_file)
            ydl_opts.update({
                "outtmpl": out_tmpl,
                "progress_hooks": [item_progress_hook],
                "windowsfilenames": True,
                "overwrites": True,
                "noplaylist": True,
            })
            _apply_format_options(ydl_opts, quality_id, format_type)

            direct_url = (item.get("direct_media_url") or "").strip()
            media_type = (item.get("media_type") or "").strip()
            if format_type == "audio" and media_type == "image":
                continue
            if direct_url and (media_type == "image" or (media_type == "video" and format_type != "audio")):
                try:
                    safe_item = re.sub(r'[\\/*?:"<>|]', "", item.get("title") or f"item_{idx + 1}")[:70].strip() or f"item_{idx + 1}"
                    _download_binary_media(
                        direct_url,
                        os.path.join(playlist_temp_dir, f"{idx + 1:02d}_{safe_item}"),
                        media_kind=media_type or "video",
                    )
                    continue
                except Exception:
                    pass

            try:
                _extract_with_fallbacks(item_url, ydl_opts, download=True, cookie_file=cookie_file)
            except Exception as item_err:
                if detect_platform(item_url) != "youtube" and _is_no_video_formats_error(item_err):
                    try:
                        p_opts = _build_base_ydl_opts(item_url, cookie_file=cookie_file)
                        p_opts.update({"skip_download": True, "ignore_no_formats_error": True, "noplaylist": True})
                        p_info = _extract_with_fallbacks(item_url, p_opts, download=False, cookie_file=cookie_file)
                        img_url = _pick_original_image_url(p_info)
                        if img_url:
                            safe_item = re.sub(r'[\\/*?:"<>|]', "", item.get("title") or f"item_{idx + 1}")[:70].strip() or f"item_{idx + 1}"
                            _download_binary_image(
                                img_url,
                                os.path.join(playlist_temp_dir, f"{idx + 1:02d}_{safe_item}"),
                                headers=p_info.get("http_headers"),
                            )
                            continue
                    except Exception:
                        pass
                print(f"Skipping failed item {item_url}: {item_err}")
                continue

        for root, _, files in os.walk(playlist_temp_dir):
            for f in sorted(files):
                if not f.endswith(".part") and not f.endswith(".ytdl"):
                    downloaded_files.append(os.path.join(root, f))

        if not downloaded_files:
            raise RuntimeError("No files could be downloaded from this collection.")

        task.status = "compressing"
        task.speed = "Packaging ZIP..."
        task.eta = "Moments"
        task.percent = 98.0

        clean_p_title = re.sub(r'[\\/*?:"<>|]', "", playlist_title)[:50].strip() or "AyushTube_Batch"
        zip_filename = f"{clean_p_title}.zip"
        zip_filepath = os.path.join(DOWNLOADS_DIR, f"{task_id}_{zip_filename}")

        with zipfile.ZipFile(zip_filepath, "w", zipfile.ZIP_DEFLATED) as zipf:
            for file_p in downloaded_files:
                zipf.write(file_p, os.path.basename(file_p))

        shutil.rmtree(playlist_temp_dir, ignore_errors=True)

        task.filepath = zip_filepath
        task.filename = zip_filename
        task.status = "completed"
        task.percent = 100.0
        task.speed = "Done"
        task.eta = "00:00"
    except Exception as e:
        task.status = "error"
        task.error_msg = str(e)
        shutil.rmtree(playlist_temp_dir, ignore_errors=True)
    finally:
        _remove_temp_cookie_file(cookie_file)
