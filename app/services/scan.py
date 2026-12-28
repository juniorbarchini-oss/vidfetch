"""Which videos a playlist or a channel has, without asking for each one."""
import json
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from app.services.errors import explain
from app.services.ytdlp import VIDEO_ID, build_base_cmd

SCAN_TIMEOUT = 90  # seconds
CHANNEL_TIMEOUT = 20  # it is only decoration, and the queue waits for it
KEEP = 600  # seconds: it is not scanned again between asking and confirming
MOST = 2000  # YouTube mixes have no end
HIDDEN = {"[Private video]", "[Deleted video]"}
CHANNEL_HOME = re.compile(r"/(?:@[^/]+|(?:channel|c|user)/[^/]+)/?")

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
_running: set[subprocess.Popen] = set()


class ScanError(RuntimeError):
    def __init__(self, message, detail=""):
        super().__init__(message)
        self.detail = detail


def stop() -> None:
    """Ends the scans in progress, which would delay the shutdown."""
    for process in list(_running):
        process.kill()


def _run(cmd, timeout=None) -> str:
    process = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    _running.add(process)
    try:
        output, errors = process.communicate(timeout=timeout or SCAN_TIMEOUT)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise ScanError("YouTube took too long to respond. Try again.") from None
    finally:
        _running.discard(process)
    if process.returncode:
        raise ScanError(explain([errors], "Could not read that link. See the technical details."), errors)
    return output


def _target(url):
    """The home page of a channel has tabs, not videos."""
    parts = urlsplit(url)
    if CHANNEL_HOME.fullmatch(parts.path):
        return urlunsplit(parts._replace(path=parts.path.rstrip("/") + "/videos"))
    return url


def _entries(info):
    seen = {}
    for item in info["entries"] if "entries" in info else [info]:
        if not item or not VIDEO_ID.fullmatch(item.get("id") or "") or item.get("title") in HIDDEN:
            continue
        seen.setdefault(item["id"], {
            "id": item["id"],
            "title": item.get("title") or "",
            "channel": item.get("channel") or item.get("uploader") or "",
        })
    return list(seen.values())


def channel_info(channel_id: str) -> dict:
    """The description of a channel and the address of its picture."""
    info = json.loads(_run(build_base_cmd() + [
        "--flat-playlist", "--playlist-items", "0", "--dump-single-json", "--", f"https://www.youtube.com/channel/{channel_id}"],
        CHANNEL_TIMEOUT))
    pictures = {item.get("id"): item.get("url") for item in info.get("thumbnails") or []}
    return {"description": info.get("description") or "", "image": pictures.get("avatar_uncropped") or ""}


def scan_playlist(url: str) -> dict:
    url = _target(url)
    with _lock:
        for old in [key for key, (at, _) in _cache.items() if time.monotonic() - at > KEEP]:
            del _cache[old]
        if url in _cache:
            return _cache[url][1]

    cmd = build_base_cmd() + [
        "--flat-playlist", "--yes-playlist", "--playlist-end", str(MOST), "--dump-single-json", "--", url,
    ]
    try:
        info = json.loads(_run(cmd))
    except ValueError as exc:
        raise ScanError("The answer from YouTube could not be understood.") from exc

    found = {"title": info.get("title") or "Playlist", "entries": _entries(info), "cut": len(info.get("entries") or []) >= MOST}
    with _lock:
        _cache[url] = (time.monotonic(), found)
    return found
