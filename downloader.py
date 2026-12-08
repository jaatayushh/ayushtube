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

    # Enable JS runtime (node/deno) for yt-dlp EJS YouTube challenges when installed
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
    elif shutil.which("deno"):
        opts["js_runtimes"] = {"deno": {}}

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
    With cookies: default client works best first, with web_safari/web/mweb/tv fallbacks.
    Without cookies: tv_simply, android_vr, web_embedded, and visionos avoid default web PO-token blocks.
    """
    if cookie_file:
        return [
            {},
            {"extractor_args": {"youtube": {"player_client": ["web_safari", "web", "mweb"]}}},
            {"extractor_args": {"youtube": {"player_client": ["tv", "tv_downgraded"]}}},
        ]
    return [
        {"extractor_args": {"youtube": {"player_client": ["tv_simply", "android_vr"]}}},
        {"extractor_args": {"youtube": {"player_client": ["web_embedded", "visionos"]}}},
        {"extractor_args": {"youtube": {"player_client": ["tv", "android_vr"]}}},
        {"extractor_args": {"youtube": {"player_client": ["ios", "mweb"]}}},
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


def _download_binary_image(image_url: str, dest_base_no_ext: str, headers: Optional[Dict[str, Any]] = None) -> str:
    import urllib.request

    req_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    if isinstance(headers, dict):
        for k, v in headers.items():
            if isinstance(k, str) and isinstance(v, str):
                req_headers[k] = v

    raw_bytes = b""
    content_type = ""

    try:
        from curl_cffi import requests as cf_requests
        resp = cf_requests.get(image_url, headers=req_headers, impersonate="chrome", timeout=25)
        resp.raise_for_status()
        raw_bytes = resp.content
        content_type = (resp.headers.get("content-type") or "").lower()
    except Exception:
        req = urllib.request.Request(image_url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=25) as r:
            raw_bytes = r.read()
            content_type = (r.headers.get("Content-Type") or "").lower()

    if not raw_bytes:
        raise RuntimeError("Downloaded image payload was empty.")

    ext = "jpg"
    if "png" in content_type or ".png" in image_url.lower():
        ext = "png"
    elif "webp" in content_type or ".webp" in image_url.lower():
        ext = "webp"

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


def _extract_with_fallbacks(url: str, base_opts: Dict[str, Any], download: bool = False, cookie_file: Optional[str] = None) -> Dict[str, Any]:
    import yt_dlp

    platform = detect_platform(url)
    strategies = _youtube_strategy_variants(cookie_file) if platform == "youtube" else [{}]
    last_error: Optional[Exception] = None

    for extra in strategies:
        opts = dict(base_opts)
        if extra:
            opts.update(extra)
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

            # Fallback for photo-only posts (e.g. Instagram photo posts: "There is no video in this post")
            if not download and _is_no_video_formats_error(last_error or exc):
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

    for idx, entry in enumerate(entries):
        v_id = entry.get("id") or f"item_{idx + 1}"
        v_title = entry.get("title") or info.get("title") or f"Media Item {idx + 1}"
        v_duration = entry.get("duration") or 0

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

        items.append({
            "index": idx + 1,
            "id": v_id,
            "title": v_title,
            "duration": v_duration,
            "duration_str": format_seconds(v_duration),
            "url": v_url,
            "thumbnail": t_url,
        })

    best_thumb = info.get("thumbnail") or (items[0]["thumbnail"] if items else "")

    return {
        "is_playlist": True,
        "platform": platform,
        "id": info.get("id"),
        "title": info.get("title") or ("Instagram Collection" if platform == "instagram" else "Media Playlist"),
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "Unknown Creator",
        "thumbnail": best_thumb,
        "total_count": len(items),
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
        return _build_playlist_payload(info, url)
    finally:
        _remove_temp_cookie_file(cookie_file)


def extract_video_info(url: str, cookies_text: str = "") -> Dict[str, Any]:
    if is_playlist_url(url):
        return extract_playlist_info(url, cookies_text=cookies_text)

    cookie_file = _create_temp_cookie_file(cookies_text)
    try:
        ydl_opts = _build_base_ydl_opts(url, cookie_file=cookie_file)
        ydl_opts.update({
            "extract_flat": False,
            "skip_download": True,
        })
        info = _extract_with_fallbacks(url, ydl_opts, download=False, cookie_file=cookie_file)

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

        return {
            "is_playlist": False,
            "is_photo": is_photo_post,
            "platform": detect_platform(info.get("webpage_url") or url),
            "id": info.get("id"),
            "title": info.get("title") or info.get("fulltitle") or "AyushTube Media",
            "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "Creator",
            "uploader_url": info.get("uploader_url") or info.get("channel_url") or "",
            "thumbnail": best_thumb,
            "duration": duration,
            "duration_str": format_seconds(duration),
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

        def _download_photo_direct() -> str:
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
        else:
            try:
                _extract_with_fallbacks(url, ydl_opts, download=True, cookie_file=cookie_file)
                for f in sorted(os.listdir(DOWNLOADS_DIR)):
                    if f.startswith(task_id + "_") and not f.endswith(".part") and not f.endswith(".ytdl"):
                        matched_file = os.path.join(DOWNLOADS_DIR, f)
                        break
            except Exception as dl_err:
                if _is_no_video_formats_error(dl_err):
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

            try:
                _extract_with_fallbacks(item_url, ydl_opts, download=True, cookie_file=cookie_file)
            except Exception as item_err:
                if _is_no_video_formats_error(item_err):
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
