import io
import re
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import version
from app.services.version import VersionCheck, later

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("a,b,expected", [
    ("1.1.0", "1.0.0", True), ("v1.10.0", "1.9.9", True), ("2.0.0", "1.9.9", True),
    ("1.0.0", "1.0.0", False), ("1.0.0", "1.1.0", False),
    ("1.1.0-beta", "1.0.0", False), (None, "1.0.0", False),
])
def test_later(a, b, expected):
    assert later(a, b) is expected


def test_avisa_de_una_version_nueva():
    check = VersionCheck("1.0.0", ask=lambda: {"tag_name": "v1.1.0"})
    check.check()
    state = check.state()
    assert state["available"] is True and state["latest"] == "1.1.0" and state["error"] is None
    assert state["url"] == "https://github.com/juniorbarchini-oss/vidfetch/releases/tag/v1.1.0"
    assert state["checked_at"]


def test_al_dia():
    check = VersionCheck("1.1.0", ask=lambda: {"tag_name": "v1.1.0"})
    check.check()
    assert check.state()["available"] is False


def test_un_fallo_conserva_lo_que_ya_se_sabia():
    answers = [{"tag_name": "v1.1.0"}, OSError("sin red")]

    def ask():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    check = VersionCheck("1.0.0", ask=ask)
    check.check()
    check.check()
    assert check.state()["available"] is True
    assert "GitHub" in check.state()["error"]


def test_revisa_cada_12_horas_tambien_tras_un_fallo():
    clock = [0.0]

    def ask():
        raise OSError

    check = VersionCheck("1.0.0", ask=ask, now=lambda: clock[0])
    assert check.due()
    check.check()
    clock[0] = 12 * 3600 - 1
    assert not check.due()
    clock[0] = 12 * 3600
    assert check.due()


def test_se_puede_desactivar():
    assert not VersionCheck("1.0.0", enabled=False).due()


def test_github_ocupado_se_explica(monkeypatch):
    def refuse(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com", 403, "rate limit", {}, io.BytesIO())
    monkeypatch.setattr(version.urllib.request, "urlopen", refuse)
    check = VersionCheck("1.0.0")
    check.check()
    assert "ocupado" in check.state()["error"]


def test_boton_revisar(monkeypatch):
    monkeypatch.setattr(main, "updates", VersionCheck("1.0.0", ask=lambda: {"tag_name": "v1.1.0"}))
    client = TestClient(main.app)
    assert client.get("/api/version").json()["latest"] is None
    assert client.post("/api/version/check").json()["latest"] == "1.1.0"


def test_todo_lleva_la_misma_version():
    for name in ("docker-compose.yml", "docker-compose.zimaos.yml"):
        assert f"image: ghcr.io/juniorbarchini-oss/vidfetch:{main.VERSION}\n" in (ROOT / name).read_text()
    assert re.search(rf"^## {re.escape(main.VERSION)}\b", (ROOT / "CHANGELOG.md").read_text(), re.M)
