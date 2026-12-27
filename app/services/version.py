"""Which version this is and whether GitHub has a newer one. It only tells: installing it is up to whoever manages the container.

Works like Nucleus: one request every 12 hours or when someone asks for it, without sending any data about the installation.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

REPOSITORY = "juniorbarchini-oss/vidfetch"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
EVERY = 12 * 3600  # seconds


def _parts(version):
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version or "")
    return tuple(int(n) for n in found.groups()) if found else None


def later(a, b) -> bool:
    x, y = _parts(a), _parts(b)
    return bool(x and y and x > y)


def ask_github() -> dict:
    request = urllib.request.Request(LATEST, headers={
        "User-Agent": "VidFetch-update-check", "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


class VersionCheck:
    def __init__(self, current, enabled=True, ask=ask_github, now=time.monotonic):
        self.current = current
        self.enabled = enabled
        self._ask = ask
        self._now = now
        self._tried = None
        self._latest = None
        self._checked_at = None
        self._error = None
        self._lock = threading.Lock()

    def due(self) -> bool:
        return self.enabled and (self._tried is None or self._now() - self._tried >= EVERY)

    def check(self) -> None:
        with self._lock:
            self._tried = self._now()
            try:
                tag = self._ask()["tag_name"]
                self._latest = tag.removeprefix("v") if _parts(tag) else None
                self._checked_at = datetime.now(timezone.utc).isoformat()
                self._error = None
            except urllib.error.HTTPError as exc:
                self._error = (
                    "GitHub is busy. Try again in a few minutes." if exc.code in (403, 429)
                    else f"GitHub answered with an error ({exc.code})."
                )
            except (OSError, ValueError, KeyError, TypeError):
                self._error = "GitHub is not responding. Check the internet connection of the server."

    def state(self) -> dict:
        available = later(self._latest, self.current)
        return {
            "current": self.current,
            "latest": self._latest,
            "available": available,
            "url": f"https://github.com/{REPOSITORY}/releases/tag/v{self._latest}" if available else None,
            "checked_at": self._checked_at,
            "error": self._error,
        }
