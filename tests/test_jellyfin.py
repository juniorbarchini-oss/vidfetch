import http.server
import threading
import time

import pytest

from app.services import jellyfin
from app.services.jellyfin import Jellyfin, JellyfinError


@pytest.fixture
def server():
    seen, answer = [], {"code": 204, "wait": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, self.headers["Authorization"]))
            time.sleep(answer["wait"])
            self.send_response(answer["code"])
            if "location" in answer:
                self.send_header("Location", answer["location"])
            self.end_headers()

        def log_message(self, *args):
            pass
    made = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=made.serve_forever, daemon=True).start()
    made.seen, made.answer, made.url = seen, answer, f"http://127.0.0.1:{made.server_port}"
    yield made
    made.shutdown()


def test_asks_for_a_scan(server):
    Jellyfin(server.url + "/base/", "secret").refresh()
    assert server.seen == [("/base/Library/Refresh", 'MediaBrowser Token="secret"')]


def test_a_long_scan_is_not_a_failure(server, monkeypatch):
    monkeypatch.setattr(jellyfin, "TIMEOUT", 0.2)
    server.answer["wait"] = 1
    Jellyfin(server.url, "secret").refresh()


@pytest.mark.parametrize("code,text", [(401, "API key"), (403, "API key"), (500, "500")])
def test_a_rejection_is_explained_without_the_key(server, code, text):
    server.answer["code"] = code
    with pytest.raises(JellyfinError, match=text) as error:
        Jellyfin(server.url, "secret").refresh()
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("url", ["http://127.0.0.1:9", "not a url", "http://[bad"])
def test_no_answer(url):
    with pytest.raises(JellyfinError, match="not responding"):
        Jellyfin(url, "secret").refresh()


@pytest.mark.parametrize("url,key,on", [("", "", False), ("http://x", "", False), ("http://x", "k", True)])
def test_needs_both_settings(url, key, on):
    assert Jellyfin(url, key).enabled is on


def test_a_redirect_does_not_take_the_key_elsewhere(server):
    server.answer.update(code=302, location=server.url + "/elsewhere")
    with pytest.raises(JellyfinError, match="final address"):
        Jellyfin(server.url, "secret").refresh()
    assert len(server.seen) == 1
