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

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"

VERSION = "1.0.0"

app = FastAPI(title="VidFetch Web", version=VERSION)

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
            "fixed_destination": str(CONFIGURED_DOWNLOAD_DIR),
        },
    )


@app.get("/api/health")
async def health():
    return JSONResponse({"status": "ok", "version": VERSION})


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
        raise HTTPException(status_code=500, detail=f"No se pudo analizar: {exc}")


@app.post("/api/download")
async def api_download(payload: DownloadRequest):
    try:
        start_download(payload.url, payload.resolution, payload.mode)
        return JSONResponse({"ok": True, "message": "Descarga iniciada"})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo iniciar la descarga: {exc}")


@app.post("/api/cancel")
async def api_cancel():
    try:
        cancelled = cancel_download()
        return JSONResponse({"ok": True, "cancelled": cancelled})
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"No se pudo cancelar: {exc}")


@app.get("/api/status")
async def api_status():
    return JSONResponse(get_status())
