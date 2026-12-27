"""Lo común a todas las llamadas a yt-dlp: enlaces admitidos y comando base."""
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

COOKIES_FILE = Path(os.environ.get("YTDLP_COOKIES_FILE", "/config/youtube_cookies.txt"))

SHORT_HOST = "youtu.be"
YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", SHORT_HOST,
}
VIDEO_PATHS = ("/shorts/", "/live/", "/embed/")

LinkKind = Literal["video", "video_in_playlist", "collection"]


def normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise ValueError("Falta el enlace")
    if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise ValueError("El enlace no es válido") from None
    if parts.scheme not in ("http", "https") or host not in YOUTUBE_HOSTS:
        raise ValueError("Solo se admiten enlaces de YouTube")
    return url


def link_kind(url: str) -> LinkKind:
    """"collection" es una playlist o un canal, sin un video concreto."""
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    has_video = (
        "v" in query
        or parts.path.startswith(VIDEO_PATHS)
        or (parts.hostname == SHORT_HOST and parts.path.strip("/") != "")
    )
    if not has_video:
        return "collection"
    return "video_in_playlist" if "list" in query else "video"


def build_base_cmd() -> list[str]:
    cmd = ["yt-dlp", "--js-runtimes", "deno"]
    if COOKIES_FILE.exists():
        cmd.extend(["--cookies", str(COOKIES_FILE)])
    return cmd
