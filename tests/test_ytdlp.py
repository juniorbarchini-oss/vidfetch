import pytest

from app.services.ytdlp import link_kind, normalize_url

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("raw,kind", [
    (f"https://www.youtube.com/watch?v={ID}", "video"),
    (f"  youtube.com/watch?v={ID} ", "video"),
    (f"https://youtu.be/{ID}?si=x", "video"),
    (f"https://m.youtube.com/shorts/{ID}", "video"),
    (f"https://www.youtube.com/live/{ID}", "video"),
    (f"https://music.youtube.com/watch?v={ID}&list=PL1", "video_in_playlist"),
    (f"https://youtu.be/{ID}?list=PL1", "video_in_playlist"),
    ("https://www.youtube.com/playlist?list=PL1", "collection"),
    ("https://www.youtube.com/@channel/videos", "collection"),
])
def test_link_kind(raw, kind):
    url = normalize_url(raw)
    assert url.startswith("https://") and link_kind(url) == kind


@pytest.mark.parametrize("raw", [
    "", "--exec=rm", "file:///etc/passwd", "https://vimeo.com/1",
    "https://youtube.com.evil.example/watch?v=1", "https://evil.example/?u=youtube.com",
    "https://[youtube.com/watch?v=1",
])
def test_rejects(raw):
    with pytest.raises(ValueError):
        normalize_url(raw)


def test_a_broken_link_is_explained():
    with pytest.raises(ValueError, match="link is not valid"):
        normalize_url("https://[youtube.com/watch?v=1")
