"""Explains the usual yt-dlp errors in plain words. The first rule that matches wins."""
import re

FULL = r"No space left on device"
LIMITED = r"HTTP Error 429|Too Many Requests"
ROBOT = r"not a bot"
REJECTED = r"HTTP Error 403|Requested format is not available"
OFFLINE = r"name resolution|Network is unreachable|Connection refused|timed out|Failed to resolve"
LOCKED = r"Permission denied|Read-only file system"

RULES = [
    (FULL, "There is no space left on the disk."),
    (LIMITED, "YouTube is limiting this connection, because of too many requests in a short time. It usually passes in a few hours."),
    (r"cookies are no longer valid", "The YouTube cookies have expired. Renew the cookies file, or delete it."),
    (ROBOT, "YouTube is asking this connection to prove that it is not a robot. It usually passes in a few hours."),
    (r"confirm your age|age.restricted", "The video is age-restricted. It needs a cookies file from your account."),
    (r"members.only|Join this channel", "The video is only for channel members."),
    (r"Private video|video is private", "The video is private."),
    (r"playlist does not exist", "The playlist does not exist or is private."),
    (r"does not pass filter \(!is_live\)", "It is a live stream in progress. Try again when it has ended."),
    (r"Premieres in|live event will begin|Premiere will begin", "The video has not been released yet."),
    (r"removed by the uploader|has been removed|account.*terminated", "The video was removed."),
    (r"not available in your country|blocked it in your country", "The video is blocked in your country."),
    (r"Requested format is not available", "YouTube did not offer the video in a usable format. It was tried with yt-dlp up to date."),
    (r"does not have a .* tab", "The channel has no regular videos. Try the link of its Shorts or live streams."),
    (r"Video unavailable|not available", "The video is not available."),
    (r"HTTP Error 403", "YouTube rejected the download (error 403), also with yt-dlp up to date. Try again later."),
    (OFFLINE, "There is no connection to YouTube. Check the internet connection of the server."),
    (LOCKED, "The downloads folder cannot be written. Check its permissions."),
]


def _split(lines) -> tuple[str, str]:
    """All the text, and only the errors: a warning may be about something that yt-dlp then solved."""
    lines = "\n".join(lines).splitlines()
    return "\n".join(lines), "\n".join(line for line in lines if line.startswith("ERROR"))


def explain(lines, otherwise="Could not download it. See the technical details.") -> str:
    text, errors = _split(lines)
    for where in (errors, text):
        for pattern, message in RULES:
            if re.search(pattern, where, re.IGNORECASE):
                return message
    return otherwise


def problem(lines) -> str | None:
    """What went wrong when it is not only about this video, so that the queue does not lose the others too."""
    text, errors = _split(lines)
    for kind, pattern, where in (
        ("disk", FULL, text), ("youtube", f"{LIMITED}|{ROBOT}", errors), ("folder", LOCKED, errors),
        ("rejected", REJECTED, errors), ("network", OFFLINE, errors),
    ):
        if re.search(pattern, where, re.IGNORECASE):
            return kind
    return None
