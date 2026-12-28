import http.client
import http.server
import os
import threading
import xml.etree.ElementTree as ET

import pytest

from app.services import library as library_module
from app.services.library import Library, clean, fetch_image

A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
JPG = b"\xff\xd8\xff rest"
INFO = {"title": "My <video> & more", "channel": "A Channel", "channel_id": "UC1", "upload_date": "20261227", "description": "Line 1\nLine 2"}


@pytest.fixture
def library(tmp_path):
    asked = []

    def channel(channel_id):
        asked.append(channel_id)
        return {"description": "About us", "image": "https://img/avatar"}
    made = Library(tmp_path / "videos", image=lambda url: JPG, channel=channel, today=lambda: "20270102")
    made.asked = asked
    return made


def put(library, video=A, ext="mp4", content="new", **info):
    source = library.folder / ".vidfetch-tmp" / f"x [{video}].{ext}"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(content)
    return library.place(source, video, {**INFO, **info}).relative_to(library.folder)


def test_places_everything_jellyfin_needs(library):
    path = put(library)
    base = f"A Channel - s2026e122701 - My _video_ & more [{A}]"
    assert str(path) == f"A Channel/Season 2026/{base}.mp4"
    folder = library.folder / "A Channel"
    assert sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()) == [
        f"Season 2026/{base}-thumb.jpg", f"Season 2026/{base}.mp4", f"Season 2026/{base}.nfo", "poster.jpg", "tvshow.nfo"]
    nfo = ET.parse(folder / "Season 2026" / f"{base}.nfo").getroot()
    assert nfo.tag == "episodedetails"
    assert {e.tag: e.text for e in nfo} == {
        "title": INFO["title"], "showtitle": "A Channel", "season": "2026", "episode": "122701",
        "aired": "2026-12-27", "plot": INFO["description"], "uniqueid": A}
    assert nfo.find("uniqueid").attrib == {"type": "youtube", "default": "true"}
    show = ET.parse(folder / "tvshow.nfo").getroot()
    assert {e.tag: e.text for e in show} == {"title": "A Channel", "plot": "About us", "uniqueid": "UC1"}


def test_videos_of_the_same_day_are_numbered(library):
    assert "e122701" in put(library, A).name and "e122702" in put(library, B).name
    assert "e122801" in put(library, C, upload_date="20261228").name
    assert library.asked == ["UC1"]


def test_downloading_again_keeps_number_and_name(library):
    first = put(library, A)
    put(library, B)
    again = put(library, A, content="better", title="Renamed on YouTube")
    assert again == first and (library.folder / again).read_text() == "better"


def test_same_name_but_another_channel(library):
    put(library, A)
    assert put(library, B, channel_id="UC2").parts[0] == "A Channel [UC2]"
    assert put(library, C, channel_id="UC2").parts[0] == "A Channel [UC2]"


def test_a_renamed_channel_keeps_its_folder(library):
    put(library, A)
    assert put(library, B, channel="New Name").parts[0] == "A Channel"


def test_respects_a_folder_made_by_hand(library):
    folder = library.folder / "A Channel"
    folder.mkdir(parents=True)
    (folder / "tvshow.nfo").write_text("<tvshow><title>Mine</title></tvshow>")
    (folder / "poster.jpg").write_text("mine")
    assert put(library).parts[0] == "A Channel"
    assert "Mine" in (folder / "tvshow.nfo").read_text() and (folder / "poster.jpg").read_text() == "mine"


def test_missing_data_does_not_stop_it(tmp_path):
    def fail(_):
        raise OSError("no network")
    library = Library(tmp_path, image=fail, channel=fail, today=lambda: "20270102")
    path = put(library, title=None, channel=None, channel_id=None, upload_date=None, description=None)
    assert str(path) == f"Unknown channel/Season 2027/Unknown channel - s2027e010201 - {A} [{A}].mp4"
    assert (tmp_path / path).with_suffix(".nfo").exists()


def test_an_answer_that_is_not_a_picture_is_not_saved(tmp_path):
    library = Library(tmp_path, image=lambda url: b"<html>", channel=lambda _: {})
    put(library)
    assert not list(tmp_path.rglob("*.jpg"))


def test_flat_layout(tmp_path):
    library = Library(tmp_path, layout="flat")
    assert str(put(library)) == f"x [{A}].mp4"
    assert not list(tmp_path.rglob("*.nfo"))


@pytest.mark.parametrize("raw,expected", [
    ('a/b\\c:d*e?f"g<h>i|j', "a_b_c_d_e_f_g_h_i_j"), ("end. . ", "end"), (".NET", "_NET"), ("..", "_"),
    ("two\nlines\x07", "two_lines_"), ("  ", "_"), ("bad \ud800", "bad _"),
])
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_long_names_fit(library):
    path = put(library, title="ñ" * 300 + "\x00", channel="漢" * 100, description="bad \x00 \ud800 text")
    assert path.name.endswith(f"[{A}].mp4")
    assert all(len(p.name.encode()) <= 255 for p in library.folder.rglob("*"))
    ET.parse(next(library.folder.rglob("*e122701*.nfo")))


def test_an_empty_channel_file_is_written_again(library):
    (library.folder / "A Channel").mkdir(parents=True)
    (library.folder / "A Channel" / "tvshow.nfo").touch()
    put(library, A)
    assert "UC1" in (library.folder / "A Channel" / "tvshow.nfo").read_text()
    assert put(library, B, channel_id="UC2").parts[0] == "A Channel [UC2]"


def test_a_failed_write_leaves_the_previous_file(library, monkeypatch):
    nfo = (library.folder / put(library, A)).with_suffix(".nfo")
    before = nfo.read_text()

    def full(*args):
        raise OSError("No space left on device")
    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        put(library, A, title="Other")
    assert nfo.read_text() == before


@pytest.mark.parametrize("error", [http.client.IncompleteRead(b""), ValueError("not JSON"), OSError(), RuntimeError()])
def test_decoration_never_spoils_a_download(tmp_path, error):
    def fail(_):
        raise error
    library = Library(tmp_path, image=fail, channel=fail)
    assert (tmp_path / put(library)).exists()


def test_a_picture_that_is_cut_off_is_rejected():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(JPG)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(OSError):
        fetch_image(f"http://127.0.0.1:{server.server_port}/")
    server.shutdown()


def test_a_channel_that_fails_is_not_asked_for_every_video(tmp_path):
    asked, clock = [], [0.0]

    def fail(channel_id):
        asked.append(channel_id)
        raise RuntimeError("blocked")
    library = Library(tmp_path, image=lambda _: JPG, channel=fail, now=lambda: clock[0])
    put(library, A)
    put(library, B)
    assert asked == ["UC1"]
    clock[0] = library_module.ASK_AGAIN + 1
    put(library, C)
    assert asked == ["UC1", "UC1"]


def test_the_channel_id_may_have_spaces_around(library):
    folder = library.folder / "Old Name"
    folder.mkdir(parents=True)
    (folder / "tvshow.nfo").write_text('<tvshow><uniqueid type="youtube">\n  UC1\n</uniqueid></tvshow>')
    assert put(library).parts[0] == "Old Name"


def test_downloading_again_keeps_the_year(library):
    first = put(library, A)
    assert put(library, A, upload_date=None) == first
    nfo = ET.parse((library.folder / first).with_suffix(".nfo"))
    assert nfo.findtext("aired") == "2026-12-27" and nfo.findtext("season") == "2026"
