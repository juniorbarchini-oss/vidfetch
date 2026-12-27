import json
import subprocess

from app.services.ytdlp import build_base_cmd, link_kind, normalize_url

SCAN_TIMEOUT = 90  # segundos
PLAYLIST_RESOLUTIONS = ["1080", "720", "480"]


def extract_resolutions(formats):
    """Solo alturas en H.264, que son las que la descarga entrega."""
    heights = {
        int(item["height"])
        for item in formats
        if item.get("height") and "avc1" in (item.get("vcodec") or "")
    }
    return [str(height) for height in sorted(heights, reverse=True)]


def scan_url(url: str) -> dict:
    url = normalize_url(url)
    is_playlist = link_kind(url) == "collection"
    scope = "--flat-playlist" if is_playlist else "--no-playlist"
    cmd = build_base_cmd() + [scope, "--dump-single-json", "--", url]

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=SCAN_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("YouTube tardó demasiado en responder. Prueba otra vez.") from None
    except subprocess.CalledProcessError as exc:
        raise RuntimeError((exc.stderr or exc.stdout or str(exc)).strip()) from exc

    info = json.loads(result.stdout)
    resolutions = (
        PLAYLIST_RESOLUTIONS if is_playlist
        else extract_resolutions(info.get("formats") or [])
    )
    return {
        "title": info.get("title") or "Sin título",
        "is_playlist": is_playlist,
        "playlist_count": len(info.get("entries") or []),
        "resolutions": ["best", *resolutions],
    }
