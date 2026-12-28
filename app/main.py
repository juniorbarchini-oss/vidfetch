import asyncio
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.services import scan
from app.services.auth import COOKIE, DAYS, Auth
from app.services.jellyfin import Jellyfin
from app.services.library import LAYOUTS, Library
from app.services.queue import GB, DownloadQueue, ytdlp_version
from app.services.scan import ScanError, scan_playlist
from app.services.store import Store
from app.services.version import VersionCheck
from app.services.ytdlp import Quality, link_kind, normalize_url, video_id

APP_DIR = Path(__file__).resolve().parent
VERSION = "1.5.0"

updates = VersionCheck(VERSION, enabled=os.environ.get("UPDATE_CHECK", "true").lower() != "false")
SECURE_COOKIE = f"{COOKIE}-secure"  # its own name: over HTTP, a browser cannot replace a cookie set over HTTPS
auth = Auth(os.environ.get("VIDFETCH_PASSWORD", ""))
queue: DownloadQueue | None = None


def number(name: str, default: float) -> float:
    text = os.environ.get(name) or str(default)
    try:
        value = float(text)
        if 0 <= value < float("inf"):
            return value
    except ValueError:
        pass
    print(f'WARNING: {name} is "{text}", but it must be a number. Using {default}.', flush=True)
    return default


def make_queue() -> DownloadQueue:
    folder = Path(os.environ.get("VIDFETCH_DOWNLOAD_DIR", "data/downloads")).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    path = Path(os.environ.get("VIDFETCH_DB", "data/vidfetch.db"))
    try:
        store = Store(path)
    except (OSError, sqlite3.Error) as exc:
        print(f"WARNING: the queue cannot be saved in {path} ({exc}). It will be lost on restart.", flush=True)
        store = Store(None)
    layout = os.environ.get("VIDFETCH_LAYOUT") or "jellyfin"
    if layout not in LAYOUTS:
        print(f'WARNING: VIDFETCH_LAYOUT is "{layout}", but it can only be jellyfin or flat. Using jellyfin.', flush=True)
        layout = "jellyfin"
    jellyfin = Jellyfin(os.environ.get("JELLYFIN_URL", ""), os.environ.get("JELLYFIN_API_KEY", ""))
    return DownloadQueue(
        store, folder, library=Library(folder, layout), jellyfin=jellyfin, version=ytdlp_version,
        wait=number("VIDFETCH_WAIT", 20), min_free=int(number("VIDFETCH_MIN_FREE_GB", 10) * GB))


async def watch_versions():
    while True:
        if updates.due():
            await asyncio.to_thread(updates.check)
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(_app):
    global queue
    queue = make_queue()
    queue.start()
    watcher = asyncio.create_task(watch_versions())
    yield
    watcher.cancel()
    scan.stop()
    await asyncio.to_thread(queue.stop)


app = FastAPI(title="VidFetch", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


def logged_in(request) -> bool:
    return any(auth.valid(request.cookies.get(name)) for name in (COOKIE, SECURE_COOKIE))


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    # Another site cannot send this header, so it cannot give orders with your session.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-vidfetch") != "1":
        return JSONResponse({"detail": "Request not allowed"}, 403)
    is_open = path in ("/login", "/api/health") or path.startswith("/static/")
    if auth.required and not is_open and not logged_in(request):
        if path == "/":
            here = path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/login?next={quote(here, safe='')}", 303)
        return JSONResponse({"detail": "Log in with your password"}, 401)
    return await call_next(request)


def page(request, name, **context):
    response = templates.TemplateResponse(request=request, name=name, context={"version": VERSION, **context})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return page(request, "index.html", locked=auth.required)


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": VERSION}


# --- password ---

class Login(BaseModel):
    password: str


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if not auth.required or logged_in(request):
        return RedirectResponse("/", 303)
    return page(request, "login.html")


@app.post("/login")
def login(body: Login, request: Request):
    token = auth.login(body.password) if auth.required else None
    if not token:
        if auth.blocked():
            raise HTTPException(429, "Too many attempts. Wait a minute.")
        raise HTTPException(401, "The password is not correct")
    response = JSONResponse({"ok": True})
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    response.set_cookie(
        SECURE_COOKIE if https else COOKIE, token, max_age=DAYS * 86400, httponly=True, samesite="lax", secure=https)
    return response


@app.post("/logout")
async def logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE)
    response.delete_cookie(SECURE_COOKIE, secure=True)
    return response


# --- queue ---

class Add(BaseModel):
    url: str
    quality: Quality = "1080"
    scope: Literal["video", "playlist"] | None = None  # for a link to a video inside a playlist
    confirmed: bool = False  # the playlist, after seeing how many videos it has
    again: bool = False  # even if it is already downloaded


@app.post("/api/add")
def add(body: Add):
    """Adds to the queue, or returns in "ask" what is still to be decided."""
    try:
        url = normalize_url(body.url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None

    kind = link_kind(url)
    if kind == "video_in_playlist" and not body.scope:
        return {"ask": "scope"}
    if kind == "collection" or (kind == "video_in_playlist" and body.scope == "playlist"):
        return add_playlist(url, body)

    video = video_id(url)
    if video in queue.waiting():
        raise HTTPException(409, "That video is already in the queue")
    if not body.again and video in queue.downloaded():
        return {"ask": "again"}
    if queue.add(video, body.quality, body.again) is None:
        raise HTTPException(409, "That video is already in the queue")
    return {"added": 1, "skipped": 0}


def add_playlist(url, body):
    try:
        found = scan_playlist(url)
    except ScanError as exc:
        queue.note(exc.detail)
        raise HTTPException(502, str(exc)) from None
    entries = found["entries"]
    if not entries:
        raise HTTPException(400, "There are no available videos in that link")
    if body.confirmed:
        return queue.add_many(entries, body.quality)
    have = queue.downloaded() | queue.waiting()
    new = sum(entry["id"] not in have for entry in entries)
    return {"ask": "confirm", "title": found["title"], "count": len(entries), "new": new, "cut": found["cut"]}


@app.get("/api/jobs")
def jobs():
    return queue.snapshot()


@app.get("/api/log")
def log():
    return {"lines": queue.log()}


@app.post("/api/jobs/cancel-all")
def cancel_all():
    return {"cancelled": queue.cancel_all()}


@app.post("/api/jobs/retry-failed")
def retry_failed():
    return {"retried": queue.retry_failed()}


@app.post("/api/resume")
def resume():
    queue.resume()
    return {"ok": True}


@app.post("/api/jobs/{job}/delete-copies")
def delete_copies(job: int):
    try:
        deleted = queue.delete_copies(job)
    except OSError as exc:
        raise HTTPException(500, f"Could not delete it: {exc.strerror}") from None
    if deleted is None:
        raise HTTPException(409, "There is no old copy to delete")
    return {"deleted": deleted}


@app.post("/api/jobs/{job}/cancel")
def cancel(job: int):
    if not queue.cancel(job):
        raise HTTPException(409, "That video is no longer in the queue")
    return {"ok": True}


@app.post("/api/jobs/{job}/retry")
def retry(job: int):
    if not queue.retry(job):
        raise HTTPException(409, "That video cannot be retried now")
    return {"ok": True}


# --- version ---

@app.get("/api/version")
async def version():
    return updates.state()


@app.post("/api/version/check")
def version_check():
    updates.check()
    return updates.state()
