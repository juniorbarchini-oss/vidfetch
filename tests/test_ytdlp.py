import pytest

from app.services.ytdlp import download_cmd, link_kind, normalize_url, picture, video_id

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("raw,kind", [
    (f"https://www.youtube.com/watch?v={ID}", "video"),
    (f"  youtube.com/watch?v={ID} ", "video"),
    (f"https://youtu.be/{ID}?si=x", "video"),
    (f"https://m.youtube.com/shorts/{ID}", "video"),
    (f"https://www.youtube.com/live/{ID}", "video"),
    (f"https://www.youtube.com/v/{ID}", "video"),
    (f"https://music.youtube.com/watch?v={ID}&list=PL1", "video_in_playlist"),
    (f"https://youtu.be/{ID}?list=PL1", "video_in_playlist"),
])
def test_video_links(raw, kind):
    url = normalize_url(raw)
    assert url.startswith("https://") and link_kind(url) == kind and video_id(url) == ID


@pytest.mark.parametrize("raw", [
    "https://www.youtube.com/playlist?list=PL1", "https://www.youtube.com/@channel/videos",
])
def test_list_links(raw):
    assert link_kind(raw) == "collection" and video_id(raw) is None


@pytest.mark.parametrize("raw", [
    "", "--exec=rm", "file:///etc/passwd", "https://vimeo.com/1",
    "https://youtube.com.evil.example/watch?v=1", "https://evil.example/?u=youtube.com",
    "https://[youtube.com/watch?v=1", "https://www.youtube.com/watch?v=short", "https://youtu.be/short",
    "https://www.youtube.com/", "https://www.youtube.com/feed/history",
])
def test_rejects(raw):
    with pytest.raises(ValueError):
        normalize_url(raw)


def test_command(tmp_path):
    cmd = download_cmd(7, ID, "720", tmp_path)
    assert cmd[-2:] == ["--", f"https://www.youtube.com/watch?v={ID}"]
    assert cmd[cmd.index("-S") + 1] == "res:720"
    assert cmd[cmd.index("-f") + 1].startswith("bv*[vcodec^=avc1]+ba[acodec^=mp4a]/")
    assert cmd[cmd.index("--merge-output-format") + 1] == "mp4"
    # The file you may already have is not touched until the queue replaces it.
    assert f"home:{tmp_path}/.vidfetch-tmp/7/new" in cmd and f"temp:{tmp_path}/.vidfetch-tmp/7" in cmd
    assert cmd[cmd.index("-o") + 1] == "%(title).150B [%(id)s].%(ext)s"
    # Without these two, a long video in pieces seems to be almost done from the start.
    assert "fragment_index,fragment_count" in cmd[cmd.index("--progress-template") + 1]
    assert "--no-playlist" in cmd and "--force-overwrites" not in cmd


def test_best_quality(tmp_path):
    cmd = download_cmd(7, ID, "max", tmp_path)
    assert cmd[cmd.index("-f") + 1] == "bv*+ba/b" and "-S" not in cmd
    assert cmd[cmd.index("--merge-output-format") + 1] == "mkv"


@pytest.mark.parametrize("width,height,codec,expected", [
    (1920, 1080, "avc1.640028", "1080p H.264"), (3840, 1600, "av01.0.12M.08", "2160p AV1"),
    (1080, 1920, "vp09.00.40.08", "1080p VP9"), (640, 480, "strange", "480p"), (None, None, None, ""),
])
def test_picture(width, height, codec, expected):
    assert picture({"width": width, "height": height, "vcodec": codec}) == expected
