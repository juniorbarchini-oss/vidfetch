"""Puts each video in its place, with the files that Jellyfin reads: a channel is a series and a year is a season."""
import os
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from app.services.scan import channel_info

LAYOUTS = ("jellyfin", "flat")
NAME = 255 - len("-thumb.jpg")  # bytes that fit in a file name, leaving room for the longest ending
CHANNEL = 100  # bytes, so that there is room left for the title
EPISODE = re.compile(r".*? - s\d{4}e(\d{6,}) - .*\[([\w-]{11})\](?:-thumb)?\.\w+", re.ASCII | re.DOTALL)
BAD_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
IMAGES = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png"}


def fetch_image(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.read(20_000_000)


def cut(text: str, size: int) -> str:
    return text.encode()[:size].decode(errors="ignore")


def clean(text: str) -> str:
    """A name that Linux, Windows and Jellyfin accept."""
    text = unicodedata.normalize("NFC", re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]', "_", text or ""))
    text = text.strip().rstrip(". ")
    if text.startswith("."):
        text = "_" + text[1:]  # Jellyfin does not look into hidden folders
    return text or "_"


def write_xml(path: Path, tag: str, fields: dict, video_or_channel: str) -> None:
    root = ET.Element(tag)
    for name, value in fields.items():
        ET.SubElement(root, name).text = BAD_XML.sub("", str(value))
    ET.SubElement(root, "uniqueid", type="youtube", default="true").text = video_or_channel
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)


class Library:
    def __init__(self, folder: Path, layout="jellyfin", image=fetch_image, channel=channel_info,
                 today=lambda: datetime.now().strftime("%Y%m%d")):
        self.folder = Path(folder)
        self.layout = layout
        self._image = image
        self._channel = channel
        self._today = today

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
        season = show / f"Season {date[:4]}"
        season.mkdir(parents=True, exist_ok=True)
        self._describe(show, channel, channel_id)

        episode, base = self._episode(season, video, date)
        if not base:
            start, end = f"{cut(clean(channel), CHANNEL).rstrip('. ')} - s{date[:4]}e{episode} - ", f" [{video}]"
            base = start + cut(clean(title), NAME - len((start + end).encode())).rstrip() + end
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
            return ET.parse(nfo).findtext("uniqueid[@type='youtube']")
        except (OSError, ET.ParseError):
            return None

    def _describe(self, show, channel, channel_id):
        """What is already there may have been made by hand, so it is not changed."""
        nfo = show / "tvshow.nfo"
        if nfo.exists() and any(show.glob("poster.*")):
            return
        found = {}
        if channel_id:
            try:
                found = self._channel(channel_id)
            except (OSError, RuntimeError):
                pass  # the picture is tried again with the next video
        if not nfo.exists():
            write_xml(nfo, "tvshow", {"title": channel, "plot": found.get("description") or ""}, channel_id)
        if found.get("image") and not any(show.glob("poster.*")):
            self._save_image(found["image"], show / "poster")

    @staticmethod
    def _episode(season, video, date):
        """Month, day and a counter. A video that is already there keeps its number and its name."""
        used = 0
        for path in season.iterdir():
            if not (found := EPISODE.fullmatch(path.name)):
                continue
            if found[2] == video:
                return found[1], re.sub(r"(?:-thumb)?\.\w+$", "", path.name)
            if found[1].startswith(date[4:]):
                used = max(used, int(found[1][4:]))
        return f"{date[4:]}{used + 1:02d}", None

    def _save_image(self, url, path) -> bool:
        try:
            data = self._image(url)
        except (OSError, ValueError):
            return False  # only decoration
        for start, extension in IMAGES.items():
            if data.startswith(start):
                path.with_name(f"{path.name}.{extension}").write_bytes(data)
                return True
        return False
