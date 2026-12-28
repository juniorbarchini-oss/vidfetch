"""Puts each video in its place, with the files that Jellyfin reads: a channel is a series and a year is a season."""
import http.client
import os
import re
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from app.services.scan import channel_info

LAYOUTS = ("jellyfin", "flat")
NAME = 255 - len("-thumb.jpg")  # bytes that fit in a file name, leaving room for the longest ending
ASK_AGAIN = 6 * 3600  # seconds, for a channel whose data could not be read
CHANNEL = 100  # bytes, so that there is room left for the title
EPISODE = re.compile(r".*? - s(\d{4})e(\d{6,}) - .*\[([\w-]{11})\](?:-thumb)?\.\w+", re.ASCII | re.DOTALL)
BAD_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
FAILURES = (OSError, RuntimeError, ValueError, http.client.HTTPException)  # of what is only decoration
IMAGES = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png"}


def fetch_image(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as response:
        data = response.read(20_000_000)
        if response.length:
            raise OSError("The picture is incomplete")
        return data


def cut(text: str, size: int) -> str:
    return text.encode()[:size].decode(errors="ignore")


def clean(text: str) -> str:
    """A name that Linux, Windows and Jellyfin accept."""
    text = unicodedata.normalize("NFC", re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]', "_", text or ""))
    text = text.strip().rstrip(". ")
    if text.startswith("."):
        text = "_" + text[1:]  # Jellyfin does not look into hidden folders
    return text or "_"


def write(path: Path, data: bytes) -> None:
    """All or nothing: a full disk or a stop does not leave half a file."""
    part = path.with_name(".vidfetch-part")
    try:
        with open(part, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, path)
    except OSError:
        part.unlink(missing_ok=True)
        raise


def write_xml(path: Path, tag: str, fields: dict, video_or_channel: str) -> None:
    root = ET.Element(tag)
    for name, value in fields.items():
        ET.SubElement(root, name).text = BAD_XML.sub("", str(value))
    ET.SubElement(root, "uniqueid", type="youtube", default="true").text = video_or_channel
    ET.indent(root)
    write(path, ET.tostring(root, encoding="UTF-8", xml_declaration=True))


class Library:
    def __init__(self, folder: Path, layout="jellyfin", image=fetch_image, channel=channel_info,
                 today=lambda: datetime.now().strftime("%Y%m%d"), now=time.monotonic):
        self.folder = Path(folder)
        self.layout = layout
        self._image = image
        self._channel = channel
        self._today = today
        self._now = now
        self._failed = {}  # when each channel failed

    def place(self, source: Path, video: str, info: dict) -> Path:
        """Moves a finished download to its place. The video goes last, so that nobody sees it without its data."""
        source = Path(source)
        if self.layout == "flat":
            target = self.folder / source.name
            os.replace(source, target)
            return target

        channel, channel_id = info.get("channel") or info.get("uploader") or "Unknown channel", info.get("channel_id") or ""
        title = info.get("title") or video
        date = info.get("upload_date") or ""
        if not re.fullmatch(r"\d{8}", date, re.ASCII):
            date = self._today()

        show = self._show(channel, channel_id)
        if found := self._existing(show, video):
            season, base, year, episode = found
            date = year + episode[:4]
        else:
            season = show / f"Season {date[:4]}"
            season.mkdir(parents=True, exist_ok=True)
            episode = self._next_episode(season, date)
            start, end = f"{cut(clean(channel), CHANNEL).rstrip('. ')} - s{date[:4]}e{episode} - ", f" [{video}]"
            base = start + cut(clean(title), NAME - len((start + end).encode())).rstrip() + end
        self._describe(show, channel, channel_id)
        write_xml(season / f"{base}.nfo", "episodedetails", {
            "title": title, "showtitle": channel, "season": int(date[:4]), "episode": int(episode),
            "aired": f"{date[:4]}-{date[4:6]}-{date[6:]}", "plot": info.get("description") or "",
        }, video)
        for name in ("maxresdefault", "hqdefault"):  # not every video has the large one
            if self._save_image(f"https://i.ytimg.com/vi/{video}/{name}.jpg", season / f"{base}-thumb"):
                break
        target = season / (base + source.suffix)
        os.replace(source, target)
        return target

    def _show(self, channel, channel_id):
        """The folder of the channel, even if it was renamed or if another channel has the same name."""
        name = cut(clean(channel), CHANNEL).rstrip(". ")
        if channel_id:
            for nfo in self.folder.glob("*/tvshow.nfo"):
                if self._id(nfo) == channel_id:
                    return nfo.parent
            if self._id(self.folder / name / "tvshow.nfo"):
                return self.folder / f"{name} [{clean(channel_id)}]"
        return self.folder / name

    @staticmethod
    def _id(nfo):
        try:
            return (ET.parse(nfo).findtext("uniqueid[@type='youtube']") or "").strip()
        except (OSError, ET.ParseError):
            return None

    def _describe(self, show, channel, channel_id):
        """What is already there may have been made by hand, so it is not changed."""
        nfo = show / "tvshow.nfo"
        described = nfo.exists() and nfo.stat().st_size > 0
        if described and any(show.glob("poster.*")):
            return
        found = {}
        failed = self._failed.get(channel_id)
        if channel_id and (failed is None or self._now() - failed > ASK_AGAIN):
            try:
                found = self._channel(channel_id)
            except FAILURES:
                self._failed[channel_id] = self._now()
        if not described:
            write_xml(nfo, "tvshow", {"title": channel, "plot": found.get("description") or ""}, channel_id)
        if found.get("image") and not any(show.glob("poster.*")):
            self._save_image(found["image"], show / "poster")

    @staticmethod
    def _existing(show, video):
        """A video that is already there keeps its season, its number and its name, whatever YouTube says now."""
        for path in show.glob("Season */*"):
            if (found := EPISODE.fullmatch(path.name)) and found[3] == video:
                return path.parent, re.sub(r"(?:-thumb)?\.\w+$", "", path.name), found[1], found[2]
        return None

    @staticmethod
    def _next_episode(season, date):
        """Month, day and a counter."""
        numbers = [found[2] for path in season.iterdir() if (found := EPISODE.fullmatch(path.name))]
        used = [int(number[4:]) for number in numbers if number.startswith(date[4:])]
        return f"{date[4:]}{max(used, default=0) + 1:02d}"

    def _save_image(self, url, path) -> bool:
        try:
            data = self._image(url)
        except FAILURES:
            return False  # only decoration
        for start, extension in IMAGES.items():
            if data.startswith(start):
                write(path.with_name(f"{path.name}.{extension}"), data)
                return True
        return False
