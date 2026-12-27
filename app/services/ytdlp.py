"""What every call to yt-dlp shares: supported links and base command."""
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
        raise ValueError("The link is missing")
    if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise ValueError("The link is not valid") from None
    if parts.scheme not in ("http", "https") or host not in YOUTUBE_HOSTS:
        raise ValueError("Only YouTube links are supported")
    return url


def link_kind(url: str) -> LinkKind:
    """"collection" is a playlist or a channel, without a specific video."""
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
