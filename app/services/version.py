"""Qué versión es esta y si hay otra más nueva en GitHub. Solo avisa: instalarla es cosa de quien gestiona el contenedor.

Hace lo mismo que Nucleus: una consulta cada 12 horas o cuando alguien la pide, sin enviar datos de la instalación.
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
EVERY = 12 * 3600  # segundos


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
                    "GitHub está ocupado. Prueba en unos minutos." if exc.code in (403, 429)
                    else f"GitHub respondió con un error ({exc.code})."
                )
            except (OSError, ValueError, KeyError, TypeError):
                self._error = "GitHub no responde. Revisa la conexión a internet del servidor."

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
