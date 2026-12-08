# AyushTube

Universal video & audio downloader (Web + Android), developed by **Ayush (`@jaatayushh`)**.

## Structure

- `/` — FastAPI + `yt-dlp[curl-cffi]` + FFmpeg backend and AMOLED black web interface (`main.py`, `downloader.py`, `static/`)
- `/android` — AyushTube Android app (`com.ayushtube.app`, rebranded from GPL-3.0 `Seal` by JunkFood02)
- `/.github/workflows/android.yml` — Automated Gradle test + signed APK release workflow

## Pre-loaded Server Cookies (YouTube / Instagram)

The web server automatically loads cookies silently in priority order with no UI prompt:

1. Environment variables: `AYUSHTUBE_COOKIES`, `YT_COOKIES`, `YOUTUBE_COOKIES`, `IG_COOKIES`, `INSTAGRAM_COOKIES`, `COOKIES_TXT` (Netscape `cookies.txt`, Cookie-Editor JSON, or base64-encoded).
2. Secret / local cookie files: `AYUSHTUBE_COOKIES_FILE`, `COOKIES_FILE`, `/etc/secrets/cookies.txt`, `/etc/secrets/cookies.json`, `/etc/secrets/youtube_cookies.txt`, `/etc/secrets/instagram_cookies.txt`, or local gitignored `cookies.txt` / `cookies.json`.

Both Netscape `cookies.txt` and Cookie-Editor JSON arrays are accepted and normalized automatically.
