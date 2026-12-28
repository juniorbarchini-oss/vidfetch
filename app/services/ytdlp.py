"""Supported links and yt-dlp commands."""
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

COOKIES_FILE = Path(os.environ.get("YTDLP_COOKIES_FILE", "/config/youtube_cookies.txt"))
TEMP = ".vidfetch-tmp"

SHORT_HOST = "youtu.be"
YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", SHORT_HOST,
}
VIDEO_PATH = re.compile(r"/(?:shorts|live|embed|v)/([^/]+)")
CHANNEL_PATH = re.compile(r"/(?:@[^/]+|(?:channel|c|user)/[^/]+)(?:/.*)?")
VIDEO_ID = re.compile(r"[\w-]{11}", re.ASCII)

LinkKind = Literal["video", "video_in_playlist", "collection"]
Quality = Literal["1080", "720", "480", "max"]


def _video_part(parts):
    """What takes the place of the ID in a video link; None if it is not a video link."""
    if parts.hostname == SHORT_HOST:
        return parts.path.strip("/")
    if found := VIDEO_PATH.match(parts.path):
        return found[1]
    return parse_qs(parts.query).get("v", [None])[0]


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
    video = _video_part(parts)
    if video is not None and not VIDEO_ID.fullmatch(video):
        raise ValueError("The video link is incomplete")
    if video is None and "list" not in parse_qs(parts.query) and not CHANNEL_PATH.fullmatch(parts.path):
        raise ValueError("The link does not lead to a video, a playlist or a channel")
    return url


def video_id(url: str) -> str | None:
    return _video_part(urlsplit(url))


def link_kind(url: str) -> LinkKind:
    """"collection" is a playlist or a channel, without a specific video."""
    if video_id(url) is None:
        return "collection"
    return "video_in_playlist" if "list" in parse_qs(urlsplit(url).query) else "video"


CODECS = {"avc": "H.264", "h264": "H.264", "vp9": "VP9", "vp09": "VP9", "av01": "AV1", "hev": "HEVC", "hvc": "HEVC"}


def picture(info: dict) -> str:
    """The real quality, as YouTube names it: 1080p VP9. A wide film of 3840x1600 is 2160p there."""
    sides = sorted(side for side in (info.get("width"), info.get("height")) if side)
    if len(sides) < 2:
        return ""
    lines = max(sides[0], round(sides[1] * 9 / 16))
    codec = next((name for start, name in CODECS.items() if (info.get("vcodec") or "").startswith(start)), "")
    return f"{lines}p {codec}".strip()


def build_base_cmd() -> list[str]:
    cmd = ["yt-dlp", "--js-runtimes", "deno", "--encoding", "utf-8"]
    if COOKIES_FILE.exists():
        cmd.extend(["--cookies", str(COOKIES_FILE)])
    return cmd


def download_cmd(job: int, video: str, quality: str, folder: Path) -> list[str]:
    temp = folder / TEMP / str(job)  # the result ends up in temp/new, and the library puts it in its place
    if quality == "max":
        wanted, container = ["-f", "bv*+ba/b"], "mkv"
    else:
        # "res" measures the short side, so it is also right for vertical videos.
        wanted, container = [
            "-f", "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[ext=mp4]/bv*+ba/b", "-S", f"res:{quality}",
        ], "mp4"
    return build_base_cmd() + [
        "--no-playlist", "--newline", "--no-quiet", "--progress",
        # Lines with our own prefix, so as not to depend on the texts of yt-dlp.
        "--progress-template",
        "download:VFP %(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,fragment_index,fragment_count})j",
        "--print", "before_dl:VFI %(.{title,channel,uploader,channel_id,upload_date,description,width,height,vcodec,format_id})j",
        "--print", "after_move:VFF %(filepath)s",
        # A live stream in progress never ends and would block the queue.
        "--match-filters", "!is_live",
        *wanted, "--merge-output-format", container,
        "-P", f"home:{temp / 'new'}", "-P", f"temp:{temp}",
        "-o", "%(title).150B [%(id)s].%(ext)s",
        "--", f"https://www.youtube.com/watch?v={video}",
    ]
