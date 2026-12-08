import os
import threading
import uuid
import asyncio
import json
import urllib.parse
from typing import List
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import downloader

app = FastAPI(
    title="AyushTube Studio API",
    description="Ad-Free Universal Media Downloader by Ayush (@jaatayushh)",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class InfoRequest(BaseModel):
    url: str
    cookies_text: str = ""
    mode: str = "auto"


class CookiesValidateRequest(BaseModel):
    cookies_text: str = ""


class DownloadRequest(BaseModel):
    url: str
    quality_id: str
    format_type: str = "video"
    title: str = ""
    cookies_text: str = ""
    direct_media_url: str = ""


class PlaylistItem(BaseModel):
    id: str
    title: str
    url: str
    direct_media_url: str = ""
    media_type: str = ""


class PlaylistDownloadRequest(BaseModel):
    playlist_title: str
    items: List[PlaylistItem]
    quality_id: str = "audio_mp3_320"
    format_type: str = "audio"
    cookies_text: str = ""


def _friendly_extract_error(error_str: str) -> str:
    lower = error_str.lower()
    if "private video" in lower:
        return "This media is private or restricted by the source platform."
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return "Age-restricted content could not be unlocked with the current server session."
    if "confirm you\u2019re not a bot" in lower or "confirm you're not a bot" in lower or "sign in to confirm" in lower:
        return "YouTube temporarily rate-limited or blocked this server request. Refresh server cookies or retry shortly."
    if "instagram" in lower and ("stories" in lower or "could not load posts" in lower or "could not resolve instagram" in lower):
        return error_str
    if "instagram" in lower and ("login" in lower or "cookie" in lower or "rate-limit" in lower or "empty" in lower or "restricted" in lower):
        return "Instagram restricted this link (private/login-required post or cloud IP limit). Active Instagram server cookies are required for restricted posts, Stories, and profiles."
    if "video unavailable" in lower or "not available" in lower:
        return "Media is unavailable or removed."
    return f"Unable to extract media: {error_str[:200]}"


# Keep-Alive & Health Ping endpoints for UptimeRobot / Render
@app.get("/health")
@app.get("/ping")
@app.head("/health")
@app.head("/ping")
async def health_check():
    return JSONResponse(content={"status": "online", "app": "AyushTube", "version": "3.0.0", "active": True})


@app.get("/api/capabilities")
async def get_capabilities():
    caps = downloader.check_capabilities()
    return {
        "success": True,
        "app": "AyushTube",
        "version": "3.0.0",
        "developer": "Ayush (@jaatayushh)",
        **caps,
    }


@app.post("/api/cookies/validate")
async def validate_cookies(req: CookiesValidateRequest):
    normalized, stats = downloader.normalize_cookies_content(req.cookies_text)
    if not stats.get("valid"):
        raise HTTPException(
            status_code=400,
            detail="Could not parse cookies. Export Netscape cookies.txt or Cookie-Editor JSON array and try again.",
        )
    return {"success": True, "stats": stats, "normalized_netscape": normalized}


@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>AyushTube backend running. Static UI initializing...</h1>")


@app.post("/api/info")
async def get_video_info(req: InfoRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL is required.")

    loop = asyncio.get_event_loop()
    try:
        info = await loop.run_in_executor(None, downloader.extract_video_info, url, req.cookies_text, req.mode)
        return {"success": True, "data": info}
    except Exception as e:
        raise HTTPException(status_code=400, detail=_friendly_extract_error(str(e)))


@app.post("/api/download")
async def create_download(req: DownloadRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Video URL is required.")

    task_id = str(uuid.uuid4())[:10]
    task = downloader.TaskState(task_id=task_id, url=url)

    with downloader.tasks_lock:
        downloader.tasks[task_id] = task

    t = threading.Thread(
        target=downloader.start_download_thread,
        args=(task_id, url, req.quality_id, req.format_type, req.title, req.cookies_text, req.direct_media_url),
        daemon=True,
    )
    t.start()

    return {"success": True, "task_id": task_id}


@app.post("/api/playlist/download")
async def create_playlist_download(req: PlaylistDownloadRequest):
    if not req.items:
        raise HTTPException(status_code=400, detail="No items selected.")

    task_id = str(uuid.uuid4())[:10]
    task = downloader.TaskState(task_id=task_id, url=req.items[0].url if req.items else "")

    with downloader.tasks_lock:
        downloader.tasks[task_id] = task

    items_dicts = [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in req.items]

    t = threading.Thread(
        target=downloader.start_playlist_download_thread,
        args=(task_id, items_dicts, req.quality_id, req.format_type, req.playlist_title, req.cookies_text),
        daemon=True,
    )
    t.start()

    return {"success": True, "task_id": task_id}


@app.get("/api/status/{task_id}")
async def get_task_status(task_id: str):
    task = downloader.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found.")
    return task.to_dict()


@app.get("/api/progress/{task_id}")
async def stream_progress(task_id: str):
    task = downloader.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found.")

    async def event_generator():
        while True:
            t = downloader.get_task(task_id)
            if not t:
                break
            data = t.to_dict()
            yield f"data: {json.dumps(data)}\n\n"

            if t.status in ["completed", "error"]:
                break
            await asyncio.sleep(0.4)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/file/{task_id}")
async def download_file(task_id: str):
    task = downloader.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found.")

    if task.status != "completed" or not task.filepath or not os.path.exists(task.filepath):
        raise HTTPException(status_code=400, detail="File is not ready or failed to generate.")

    filename = task.filename or f"media_{task_id}.mp4"
    safe_filename = urllib.parse.quote(filename.encode("utf-8"))

    return FileResponse(
        path=task.filepath,
        filename=filename,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_filename}",
        },
    )


if __name__ == "__main__":
    import uvicorn
    print("AyushTube Server starting at http://127.0.0.1:8000 ...")
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
