# AyushTube • Universal Media Downloader (Android + Web Studio)

**Developed by [Ayush (@jaatayushh)](https://github.com/jaatayushh)** — free, ad-free, and open source under **GNU GPL v3.0** (Android app rebranded from [`JunkFood02/Seal`](https://github.com/JunkFood02/Seal)).

---

## 📱 AyushTube for Android (`/android`)
- Full Jetpack Compose Material 3 app (`com.ayushtube.app`, built cleanly in GitHub Actions)
- Built on `yt-dlp` (`youtubedl-android`), `FFmpeg`, and `aria2c`
- Built-in **WebView Cookie Generator** & database storage for YouTube age-restricted / bot-checked videos and Instagram Reels/Posts
- Playlist & batch downloads, SponsorBlock, subtitle embedding, custom command templates, and direct self-update checks from GitHub Releases
- **Download Latest APK**: [GitHub Releases](https://github.com/jaatayushh/ayushtube/releases/latest)

## 🌐 AyushTube Web Studio (`/` — Live on Render & Vercel)
- **Universal Extractor**: YouTube (Videos, Shorts, Playlists), Instagram (Reels, Posts, Carousels), TikTok, X/Twitter, Reddit, SoundCloud, Vimeo, and 1000+ `yt-dlp` sites
- **Personal Cookies Vault**: Paste Netscape `cookies.txt` or Cookie-Editor JSON directly in the web UI (or upload `.txt`/`.json`). Stored strictly in your browser and cleaned up right after extraction
- **YouTube + Instagram Reliability**: Uses `yt-dlp[default,curl-cffi]`, Node.js JS runtime in Docker for YouTube EJS challenges, browser TLS impersonation, portrait + landscape resolution matching (`1080x1920` & `1920x1080`), and multi-item carousel ZIP batching
- **Modern Accessible UI**: Native `<dialog closedby="any">` modals, semantic `<progress>`, live SSE metrics, and direct Android APK download banner

---

## 🚀 Running Web Studio Locally
```bash
pip install -r requirements.txt
python main.py
```
Open `http://127.0.0.1:8000` in your browser. Optional server-wide cookies fallback can be configured via `AYUSHTUBE_COOKIES` environment variable on Render.

## 🤖 Building Android APKs
Push to `main` (or trigger `.github/workflows/android.yml` manually in GitHub Actions) to build signed release APKs (`AyushTube-3.0.0-universal.apk`, `arm64-v8a`, `armeabi-v7a`, `x86`, `x86_64`) and publish them to GitHub Releases.

---

## 📄 License & Credits
- **Developer**: [Ayush (@jaatayushh)](https://github.com/jaatayushh)
- **Android Base**: Upstream [`JunkFood02/Seal`](https://github.com/JunkFood02/Seal) licensed under [GNU GPL v3.0](LICENSE)
- **Core Engines**: [`yt-dlp`](https://github.com/yt-dlp/yt-dlp), [`youtubedl-android`](https://github.com/yausername/youtubedl-android), [`FFmpeg`](https://ffmpeg.org/), [`aria2`](https://github.com/aria2/aria2)
