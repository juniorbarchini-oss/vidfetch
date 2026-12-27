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


def test_reports_a_new_version():
    check = VersionCheck("1.0.0", ask=lambda: {"tag_name": "v1.1.0"})
    check.check()
    state = check.state()
    assert state["available"] is True and state["latest"] == "1.1.0" and state["error"] is None
    assert state["url"] == "https://github.com/juniorbarchini-oss/vidfetch/releases/tag/v1.1.0"
    assert state["checked_at"]


def test_up_to_date():
    check = VersionCheck("1.1.0", ask=lambda: {"tag_name": "v1.1.0"})
    check.check()
    assert check.state()["available"] is False


def test_a_failure_keeps_what_was_known():
    answers = [{"tag_name": "v1.1.0"}, OSError("no network")]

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


def test_checks_every_12_hours_also_after_a_failure():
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


def test_can_be_disabled():
    assert not VersionCheck("1.0.0", enabled=False).due()


def test_busy_github_is_explained(monkeypatch):
    def refuse(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com", 403, "rate limit", {}, io.BytesIO())
    monkeypatch.setattr(version.urllib.request, "urlopen", refuse)
    check = VersionCheck("1.0.0")
    check.check()
    assert "busy" in check.state()["error"]


def test_check_button(monkeypatch):
    monkeypatch.setattr(main, "updates", VersionCheck("1.0.0", ask=lambda: {"tag_name": "v1.1.0"}))
    client = TestClient(main.app)
    assert client.get("/api/version").json()["latest"] is None
    assert client.post("/api/version/check").json()["latest"] == "1.1.0"


def test_everything_has_the_same_version():
    for name in ("docker-compose.yml", "docker-compose.zimaos.yml"):
        assert f"image: ghcr.io/juniorbarchini-oss/vidfetch:{main.VERSION}\n" in (ROOT / name).read_text()
    assert re.search(rf"^## {re.escape(main.VERSION)}\b", (ROOT / "CHANGELOG.md").read_text(), re.M)
