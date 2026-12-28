import json
import threading

import pytest

from app.services import scan

A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
LIST = "https://www.youtube.com/playlist?list=PL1"
JSON = json.dumps({"_type": "playlist", "title": "A list", "entries": [
    {"id": A, "title": "One", "channel": "Channel"}, {"id": B, "title": "[Private video]"},
    {"id": C, "title": "Three", "uploader": "Other"}, {"id": A, "title": "One"}, {"id": "UCchannel", "title": "x"},
]})


@pytest.fixture(autouse=True)
def forget():
    scan._cache.clear()


def test_list_without_private_or_repeated(fake_ytdlp):
    args = fake_ytdlp(f"echo '{JSON}'")
    found = scan.scan_playlist(LIST)
    sent = args.read_text().splitlines()
    assert sent[-2:] == ["--", LIST] and "--flat-playlist" in sent and "--yes-playlist" in sent
    assert found["title"] == "A list"
    assert found["entries"] == [
        {"id": A, "title": "One", "channel": "Channel"}, {"id": C, "title": "Three", "channel": "Other"},
    ]


def test_does_not_scan_twice(fake_ytdlp):
    fake_ytdlp(f"echo '{JSON}'")
    first = scan.scan_playlist(LIST)
    fake_ytdlp("exit 1")
    assert scan.scan_playlist(LIST) == first


@pytest.mark.parametrize("url,sent", [
    ("https://www.youtube.com/@channel", "https://www.youtube.com/@channel/videos"),
    ("https://www.youtube.com/channel/UC1/", "https://www.youtube.com/channel/UC1/videos"),
    ("https://www.youtube.com/@channel/shorts", "https://www.youtube.com/@channel/shorts"),
])
def test_channel(fake_ytdlp, url, sent):
    args = fake_ytdlp(f"echo '{JSON}'")
    scan.scan_playlist(url)
    assert args.read_text().splitlines()[-1] == sent


def test_live_page_of_a_channel_is_a_single_video(fake_ytdlp):
    fake_ytdlp("echo '" + json.dumps({"id": A, "title": "Live", "channel": "Channel"}) + "'")
    assert len(scan.scan_playlist("https://www.youtube.com/@channel/live")["entries"]) == 1


def test_timeout(fake_ytdlp, monkeypatch):
    fake_ytdlp("exec sleep 5")
    monkeypatch.setattr(scan, "SCAN_TIMEOUT", 0.2)
    with pytest.raises(scan.ScanError, match="took too long"):
        scan.scan_playlist(LIST)


def test_error_is_explained(fake_ytdlp):
    fake_ytdlp("echo 'ERROR: [youtube:tab] PL1: YouTube said: The playlist does not exist.' >&2; exit 1")
    with pytest.raises(scan.ScanError, match="does not exist"):
        scan.scan_playlist(LIST)


def test_error_keeps_the_technical_detail(fake_ytdlp):
    fake_ytdlp("echo 'ERROR: something odd' >&2; exit 1")
    with pytest.raises(scan.ScanError, match="read that link") as error:
        scan.scan_playlist(LIST)
    assert "ERROR: something odd" in error.value.detail


def test_says_when_the_list_is_cut(fake_ytdlp, monkeypatch):
    fake_ytdlp(f"echo '{JSON}'")
    assert scan.scan_playlist(LIST)["cut"] is False
    scan._cache.clear()
    monkeypatch.setattr(scan, "MOST", 5)
    assert scan.scan_playlist(LIST)["cut"] is True


def test_stop_ends_a_running_scan(fake_ytdlp, wait_until):
    fake_ytdlp("exec sleep 30")
    failed = []

    def run():
        try:
            scan.scan_playlist(LIST)
        except scan.ScanError as exc:
            failed.append(exc)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    wait_until(lambda: scan._running)
    scan.stop()
    thread.join(3)
    assert failed and not scan._running


def test_channel_info(fake_ytdlp):
    args = fake_ytdlp("echo '" + json.dumps({"description": "About", "thumbnails": [
        {"id": "banner", "url": "https://img/banner"}, {"id": "avatar_uncropped", "url": "https://img/avatar"}]}) + "'")
    assert scan.channel_info("UC1") == {"description": "About", "image": "https://img/avatar"}
    sent = args.read_text().splitlines()
    assert sent[-2:] == ["--", "https://www.youtube.com/channel/UC1"] and sent[sent.index("--playlist-items") + 1] == "0"


def test_channel_info_does_not_hold_the_queue(fake_ytdlp, monkeypatch):
    fake_ytdlp("exec sleep 5")
    monkeypatch.setattr(scan, "CHANNEL_TIMEOUT", 0.2)
    with pytest.raises(scan.ScanError, match="too long"):
        scan.channel_info("UC1")
