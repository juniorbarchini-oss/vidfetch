import pytest

from app.services.errors import explain


@pytest.mark.parametrize("line,expected", [
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private"),
    ("ERROR: [youtube] x: Video unavailable. This video has been removed by the uploader", "removed"),
    ("ERROR: [youtube] x: Video unavailable", "is not available"),
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "cookies"),
    ("ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate", "age"),
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "403"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "space"),
    ("ERROR: [youtube] x: Join this channel to get access to members-only content", "members"),
    ("ERROR: [youtube] x: Premieres in 3 hours", "yet"),
    ("[download] Clip does not pass filter (!is_live), skipping ..", "live"),
    ("ERROR: Unable to download webpage: [Errno -3] Temporary failure in name resolution", "connection"),
    ("ERROR: [youtube] x: Requested format is not available. Use --list-formats", "update yt-dlp"),
    ("ERROR: [youtube:tab] @x: This channel does not have a videos tab", "no regular videos"),
    ("ERROR: something odd", "details"),
])
def test_explain(line, expected):
    assert expected in explain([line])
