"""Explains the usual yt-dlp errors in plain words. The first rule that matches wins."""
import re

RULES = [
    (r"No space left on device", "There is no space left on the disk."),
    (r"not a bot|cookies are no longer valid", "YouTube wants to check that you are not a robot. Renew the cookies file."),
    (r"confirm your age|age.restricted", "The video is age-restricted. It needs a cookies file from your account."),
    (r"members.only|Join this channel", "The video is only for channel members."),
    (r"Private video|video is private", "The video is private."),
    (r"playlist does not exist", "The playlist does not exist or is private."),
    (r"does not pass filter \(!is_live\)", "It is a live stream in progress. Try again when it has ended."),
    (r"Premieres in|live event will begin|Premiere will begin", "The video has not been released yet."),
    (r"removed by the uploader|has been removed|account.*terminated", "The video was removed."),
    (r"not available in your country|blocked it in your country", "The video is blocked in your country."),
    (r"Requested format is not available", "YouTube did not offer the video in a usable format. Restart the container to update yt-dlp, then retry."),
    (r"does not have a .* tab", "The channel has no regular videos. Try the link of its Shorts or live streams."),
    (r"Video unavailable|not available", "The video is not available."),
    (r"HTTP Error 429|Too Many Requests", "YouTube received too many requests. Try again later."),
    (r"HTTP Error 403", "YouTube rejected the download (error 403). Restart the container to update yt-dlp, then retry."),
    (r"name resolution|Network is unreachable|Connection refused|timed out|Failed to resolve", "There is no connection to YouTube. Check the internet connection of the server."),
    (r"Permission denied", "The downloads folder cannot be written. Check its permissions."),
]


def explain(lines, otherwise="Could not download it. See the technical details.") -> str:
    text = "\n".join(lines)
    for pattern, message in RULES:
        if re.search(pattern, text, re.IGNORECASE):
            return message
    return otherwise
