import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.services.yt_service import scan_url
from app.services.download_service import (
    CONFIGURED_DOWNLOAD_DIR,
    cancel_download,
    get_status,
    start_download,
)
from app.services.version import VersionCheck

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"

VERSION = "1.2.0"

updates = VersionCheck(VERSION, enabled=os.environ.get("UPDATE_CHECK", "true").lower() != "false")


async def watch_versions():
    while True:
        if updates.due():
            await asyncio.to_thread(updates.check)
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(_app):
    watcher = asyncio.create_task(watch_versions())
    yield
    watcher.cancel()


app = FastAPI(title="VidFetch Web", version=VERSION, lifespan=lifespan)

app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


class ScanRequest(BaseModel):
    url: str


class DownloadRequest(BaseModel):
    url: str
    resolution: str
    mode: str = "single"


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_name": "VidFetch Web",
            "version": VERSION,
            "fixed_destination": str(CONFIGURED_DOWNLOAD_DIR),
        },
    )


@app.get("/api/health")
async def health():
    return JSONResponse({"status": "ok", "version": VERSION})


@app.get("/api/version")
async def api_version():
    return JSONResponse(updates.state())


@app.post("/api/version/check")
def api_version_check():
    updates.check()
    return JSONResponse(updates.state())


@app.post("/api/scan")
def api_scan(payload: ScanRequest):
    try:
        result = scan_url(payload.url)
        return JSONResponse(
            {
                "ok": True,
                "title": result["title"],
                "is_playlist": result["is_playlist"],
                "playlist_count": result["playlist_count"],
                "resolutions": result["resolutions"],
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not analyze the link: {exc}")


@app.post("/api/download")
async def api_download(payload: DownloadRequest):
    try:
        start_download(payload.url, payload.resolution, payload.mode)
        return JSONResponse({"ok": True, "message": "Download started"})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not start the download: {exc}")


@app.post("/api/cancel")
async def api_cancel():
    try:
        cancelled = cancel_download()
        return JSONResponse({"ok": True, "cancelled": cancelled})
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not cancel: {exc}")


@app.get("/api/status")
async def api_status():
    return JSONResponse(get_status())
