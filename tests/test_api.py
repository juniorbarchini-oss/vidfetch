import json
import os

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import scan
from app.services.auth import Auth
from app.services.queue import DownloadQueue
from app.services.store import Store
from app.services.version import VersionCheck

A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
VIDEO = f"https://www.youtube.com/watch?v={A}"
LIST = "https://www.youtube.com/playlist?list=PL1"
JSON = json.dumps({"title": "List", "entries": [{"id": i, "title": i} for i in (A, B, C)]})
OURS = {"X-VidFetch": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    scan._cache.clear()
    monkeypatch.setattr(main, "queue", DownloadQueue(Store(tmp_path / "v.db"), tmp_path, metadata=lambda _id: {}))
    monkeypatch.setattr(main, "auth", Auth(""))
    return TestClient(main.app, headers=OURS)


def add(client, url, **more):
    return client.post("/api/add", json={"url": url, **more})


def test_video_is_added_directly(client):
    assert add(client, VIDEO, quality="720").json() == {"added": 1, "skipped": 0}
    assert client.get("/api/jobs").json()["queued"][0]["quality"] == "720"


def test_already_queued(client):
    add(client, VIDEO)
    response = add(client, VIDEO)
    assert response.status_code == 409 and "queue" in response.json()["detail"]


def test_already_downloaded_asks(client):
    (main.queue.folder / f"X [{A}].mp4").touch()
    assert add(client, VIDEO).json() == {"ask": "again"}
    assert add(client, VIDEO, again=True).json()["added"] == 1


def test_video_inside_a_playlist_asks(client, fake_ytdlp):
    fake_ytdlp(f"echo '{JSON}'")
    url = VIDEO + "&list=PL1"
    assert add(client, url).json() == {"ask": "scope"}
    assert add(client, url, scope="playlist").json() == {"ask": "confirm", "title": "List", "count": 3, "new": 3, "cut": False}
    assert client.get("/api/jobs").json()["queued"] == []
    assert add(client, url, scope="video").json()["added"] == 1


def test_playlist_asks_to_confirm(client, fake_ytdlp):
    fake_ytdlp(f"echo '{JSON}'")
    (main.queue.folder / f"X [{A}].mp4").touch()
    assert add(client, LIST).json() == {"ask": "confirm", "title": "List", "count": 3, "new": 2, "cut": False}
    assert add(client, LIST, confirmed=True).json() == {"added": 2, "skipped": 1}


@pytest.mark.parametrize("body,code", [
    ({"url": "https://vimeo.com/1"}, 400), ({"url": VIDEO, "quality": "9000"}, 422),
])
def test_rejections(client, body, code):
    assert client.post("/api/add", json=body).status_code == code


def test_scan_error(client, fake_ytdlp):
    fake_ytdlp("echo 'ERROR: x' >&2; exit 1")
    assert add(client, LIST).status_code == 502
    assert "ERROR: x" in client.get("/api/log").json()["lines"]


def test_cancel_and_retry(client):
    add(client, VIDEO)
    job = client.get("/api/jobs").json()["queued"][0]["id"]
    assert client.post(f"/api/jobs/{job}/cancel").status_code == 200
    assert client.post(f"/api/jobs/{job}/cancel").status_code == 409
    assert client.post(f"/api/jobs/{job}/retry").status_code == 200
    assert client.post("/api/jobs/cancel-all").json() == {"cancelled": 1}
    assert client.post("/api/jobs/99/retry").status_code == 409


def test_another_site_cannot_give_orders(client):
    outsider = TestClient(main.app)
    assert outsider.post("/api/jobs/cancel-all").status_code == 403
    assert outsider.post("/api/add", json={"url": VIDEO}).status_code == 403


def test_health_and_version(client, monkeypatch):
    monkeypatch.setattr(main, "updates", VersionCheck("1.0.0", ask=lambda: {"tag_name": "v1.1.0"}))
    assert client.get("/api/health").json() == {"status": "ok", "version": main.VERSION}
    assert client.post("/api/version/check").json()["latest"] == "1.1.0"


def test_page(client):
    page = client.get("/")
    assert page.status_code == 200 and "VidFetch" in page.text
    assert "Log out" not in page.text


@pytest.fixture
def locked(client, monkeypatch):
    monkeypatch.setattr(main, "auth", Auth("secret"))
    return TestClient(main.app, headers=OURS, follow_redirects=False)


def test_with_a_password_everything_is_closed(locked):
    assert locked.get("/api/jobs").status_code == 401
    assert add(locked, VIDEO).status_code == 401
    assert locked.get("/api/health").status_code == 200
    assert locked.get("/docs").status_code != 200 and locked.get("/openapi.json").status_code != 200
    response = locked.get(f"/?url=https%3A%2F%2Fyoutu.be%2F{A}")
    assert response.status_code == 303
    assert response.headers["location"] == f"/login?next=%2F%3Furl%3Dhttps%253A%252F%252Fyoutu.be%252F{A}"


def test_login(locked):
    assert locked.get("/login").status_code == 200
    assert locked.post("/login", json={"password": "wrong"}).status_code == 401
    good = locked.post("/login", json={"password": "secret"})
    assert good.status_code == 200
    cookie = good.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert locked.get("/api/jobs").status_code == 200
    assert "Log out" in locked.get("/").text
    locked.post("/logout")
    assert locked.get("/api/jobs").status_code == 401


def test_https_and_http_sessions_do_not_collide(locked):
    # A browser does not let HTTP replace a cookie that HTTPS marked as secure.
    secure = locked.post("/login", json={"password": "secret"}, headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"]
    plain = locked.post("/login", json={"password": "secret"}).headers["set-cookie"]
    assert "Secure" in secure and "Secure" not in plain
    assert secure.split("=")[0] != plain.split("=")[0]
    for cookie in (secure, plain):
        name, value = cookie.split(";")[0].split("=", 1)
        assert TestClient(main.app, cookies={name: value}).get("/api/jobs").status_code == 200
    assert len(locked.post("/logout").headers.get_list("set-cookie")) == 2


def test_works_without_a_writable_database(tmp_path, monkeypatch, capsys):
    (tmp_path / "file").touch()
    monkeypatch.setenv("VIDFETCH_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("VIDFETCH_DB", str(tmp_path / "file" / "v.db"))
    queue = main.make_queue()
    assert queue.store.count_queued() == 0
    assert "WARNING" in capsys.readouterr().out


@pytest.mark.parametrize("locked_item", ["file", "folder"])
def test_works_with_a_queue_that_became_read_only(tmp_path, monkeypatch, capsys, locked_item):
    folder = tmp_path / "config"
    path = folder / "v.db"
    Store(path).add([{"id": A, "quality": "1080"}])
    item = path if locked_item == "file" else folder
    item.chmod(0o444 if locked_item == "file" else 0o555)
    if os.access(item, os.W_OK):
        pytest.skip("root can write anywhere")
    monkeypatch.setenv("VIDFETCH_DOWNLOAD_DIR", str(tmp_path / "videos"))
    monkeypatch.setenv("VIDFETCH_DB", str(path))
    try:
        queue = main.make_queue()
        queue.recover()
        assert queue.add(B, "1080")
    finally:
        item.chmod(0o755)
    assert "WARNING" in capsys.readouterr().out


def test_retry_all_resume_and_old_copies(client):
    add(client, VIDEO)
    main.queue.store.update(1, status="error", finished_at=1)
    assert client.post("/api/jobs/retry-failed").json() == {"retried": 1}
    assert client.post("/api/resume").json() == {"ok": True}
    assert client.post("/api/jobs/1/delete-copies").status_code == 409


@pytest.mark.parametrize("text,value", [("5", 5), ("0", 0), ("2.5", 2.5), ("", 20), ("-1", 20), ("nan", 20), ("lots", 20)])
def test_numbers_in_the_configuration(monkeypatch, text, value):
    monkeypatch.setenv("VIDFETCH_WAIT", text)
    assert main.number("VIDFETCH_WAIT", 20) == value
