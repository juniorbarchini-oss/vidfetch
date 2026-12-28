import pytest

from app.services.errors import explain, problem


@pytest.mark.parametrize("line,expected", [
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private"),
    ("ERROR: [youtube] x: Video unavailable. This video has been removed by the uploader", "removed"),
    ("ERROR: [youtube] x: Video unavailable", "is not available"),
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "robot"),
    ("ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate", "age"),
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "403"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "space"),
    ("ERROR: [youtube] x: Join this channel to get access to members-only content", "members"),
    ("ERROR: [youtube] x: Premieres in 3 hours", "yet"),
    ("[download] Clip does not pass filter (!is_live), skipping ..", "live"),
    ("ERROR: Unable to download webpage: [Errno -3] Temporary failure in name resolution", "connection"),
    ("ERROR: [youtube] x: Requested format is not available. Use --list-formats", "usable format"),
    ("WARNING: [youtube] x: Unable to download webpage: HTTP Error 429: Too Many Requests\n"
     "ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "robot"),
    ("WARNING: Unable to download webpage: HTTP Error 429: Too Many Requests\nERROR: [youtube] x: Private video", "is private"),
    ("ERROR: Unable to download API page: HTTP Error 429: Too Many Requests", "limiting this connection"),
    ("ERROR: The provided YouTube account cookies are no longer valid", "Renew the cookies file"),
    ("ERROR: [youtube:tab] @x: This channel does not have a videos tab", "no regular videos"),
    ("ERROR: something odd", "details"),
])
def test_explain(line, expected):
    assert expected in explain([line])


@pytest.mark.parametrize("line,expected", [
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "youtube"),
    ("ERROR: Unable to download API page: HTTP Error 429: Too Many Requests", "youtube"),
    ("WARNING: Unable to download webpage: HTTP Error 429: Too Many Requests\nERROR: [youtube] x: Private video", None),
    ("ERROR: [Errno 13] Permission denied: '/downloads/x'", "folder"),
    ("ERROR: unable to open for writing: [Errno 30] Read-only file system: '/downloads/x'", "folder"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "disk"),
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "rejected"),
    ("ERROR: Unable to download webpage: [Errno -3] Temporary failure in name resolution", "network"),
    ("WARNING: The read operation timed out. Retrying", None),
    ("ERROR: [youtube] x: Private video", None),
    ("ERROR: [youtube] x: Sign in to confirm your age", None),
])
def test_problems_that_are_not_only_of_one_video(line, expected):
    assert problem([line]) == expected
