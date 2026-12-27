import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.main import VERSION, app
from app.services import yt_service
from app.services.yt_service import scan_url

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VIDEO_JSON = json.dumps({
    "title": "Un video",
    "formats": [
        {"height": 1080, "vcodec": "avc1.64", "ext": "mp4"},
        {"height": 720, "vcodec": "avc1.4d", "ext": "mp4"},
        {"height": 2160, "vcodec": "vp9", "ext": "webm"},
        {"height": 1440, "vcodec": "av01.0", "ext": "mp4"},
        {"height": None, "vcodec": "none", "ext": "m4a"},
    ],
})
PLAYLIST_JSON = json.dumps({
    "_type": "playlist", "title": "Una lista",
    "entries": [{"id": "a"}, {"id": "b"}, {"id": "c"}],
})


def test_video(fake_ytdlp):
    args = fake_ytdlp(f"echo '{VIDEO_JSON}'")
    result = scan_url(VIDEO)
    sent = args.read_text().splitlines()
    assert sent[-2:] == ["--", VIDEO]
    assert "--no-playlist" in sent
    assert result["title"] == "Un video"
    assert result["is_playlist"] is False
    assert result["resolutions"] == ["best", "1080", "720"]


def test_video_en_playlist(fake_ytdlp):
    args = fake_ytdlp(f"echo '{VIDEO_JSON}'")
    result = scan_url(VIDEO + "&list=PL1")
    assert "--no-playlist" in args.read_text().splitlines()
    assert result["is_playlist"] is False


def test_playlist(fake_ytdlp):
    args = fake_ytdlp(f"echo '{PLAYLIST_JSON}'")
    result = scan_url("https://www.youtube.com/playlist?list=PL1")
    assert "--flat-playlist" in args.read_text().splitlines()
    assert result["is_playlist"] is True
    assert result["playlist_count"] == 3
    assert result["resolutions"] == ["best", "1080", "720", "480"]


def test_tiempo_agotado(fake_ytdlp, monkeypatch):
    fake_ytdlp("exec sleep 5")
    monkeypatch.setattr(yt_service, "SCAN_TIMEOUT", 0.2)
    with pytest.raises(RuntimeError, match="tardó demasiado"):
        scan_url(VIDEO)


def test_no_bloquea(fake_ytdlp):
    fake_ytdlp(f"sleep 1; echo '{VIDEO_JSON}'")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    server_thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    server_thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            assert time.monotonic() < deadline, "el servidor no arrancó"
            time.sleep(0.02)
        with httpx.Client(trust_env=False, timeout=5) as client:
            scan = threading.Thread(
                target=httpx.post, args=(f"{base}/api/scan",),
                kwargs={"json": {"url": VIDEO}, "trust_env": False},
            )
            scan.start()
            time.sleep(0.3)
            start = time.monotonic()
            assert client.get(f"{base}/api/health").status_code == 200
            elapsed = time.monotonic() - start
            assert scan.is_alive(), "el análisis terminó antes de medir"
            scan.join()
        assert elapsed < 0.5
    finally:
        server.should_exit = True
        server_thread.join()


def test_enlace_invalido():
    response = TestClient(app).post("/api/scan", json={"url": "https://vimeo.com/1"})
    assert response.status_code == 400
    assert "YouTube" in response.json()["detail"]


def test_health_informa_la_version():
    assert TestClient(app).get("/api/health").json() == {"status": "ok", "version": VERSION}
