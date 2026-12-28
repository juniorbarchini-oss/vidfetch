import json
import os
import sqlite3

import pytest

from app.services.jellyfin import JellyfinError
from app.services.library import Library
from app.services.queue import Current, DownloadQueue
from app.services.store import Store

A, B, C = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"
# Behaves like the real yt-dlp: downloads in the temporary folder and moves the result.
OK = r'''
for a in "$@"; do case "$a" in home:*) home=${a#home:};; temp:*) temp=${a#temp:};; esac; url=$a; done
id=${url##*=}; mkdir -p "$temp" "$home"; echo "$id" >> "$home/../../../order.log"
echo "VFI {\"title\": \"Title $id\", \"channel\": \"Channel\"}"
echo 'VFP {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 2000000}'
'''
FINISH = '''
f="$home/Title [$id].mp4"; echo video > "$f"; echo "VFF $f"
'''


@pytest.fixture
def make(tmp_path):
    made = []

    def build(**kwargs):
        folder = tmp_path / "videos"
        folder.mkdir(exist_ok=True)
        kwargs.setdefault("library", Library(folder, layout="flat"))
        queue = DownloadQueue(Store(tmp_path / "db" / "v.db"), folder, metadata=lambda _id: {}, **kwargs)
        made.append(queue)
        return queue
    yield build
    for queue in made:
        queue.stop()


def status(queue, job):
    with queue._lock:  # the queue saves the result and cleans up in one go
        return queue.store.get(job)["status"]


def test_downloads_in_order(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + FINISH)
    q = make()
    jobs = [q.add(v, "1080") for v in (A, B, C)]
    q.start()
    wait_until(lambda: status(q, jobs[2]) == "done")
    assert (q.folder / "order.log").read_text().split() == [A, B, C]
    job = q.store.get(jobs[0])
    assert job["title"] == f"Title {A}" and job["channel"] == "Channel"
    assert not list((q.folder / ".vidfetch-tmp").glob("*"))


def test_progress(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + "exec sleep 20")
    q = make()
    q.start()
    q.add(A, "1080")
    wait_until(lambda: (q.snapshot()["active"] or {}).get("percent", 0) > 0)
    active = q.snapshot()["active"]
    assert active["percent"] == 45 and active["speed"] == 2000000
    assert active["downloaded"] == 50 and active["left"] is None
    assert not any("VFP" in line or "%" in line for line in q.log())  # one bar, not a line per step


def fragment(index, downloaded, total, status="downloading"):
    return {"status": status, "downloaded_bytes": downloaded, "total_bytes_estimate": total,
            "fragment_index": index, "fragment_count": 1270}


def test_progress_by_fragments():
    """The real start of a long video: the first total is only that of the piece in progress."""
    current = Current({}, now=lambda: 0)
    current.progress(fragment(0, 712, 712))
    assert current.percent == 0
    current.progress(fragment(1, 712, 1808480.0))
    current.progress(fragment(1, 1295187, 665647640.0))
    assert current.percent == 0
    current.progress(fragment(635, 800_000_000, 900_000_000))
    assert current.percent == 45
    current.progress(fragment(1270, 1_600_000_000, 1_600_000_000, "finished"))
    assert current.percent == 90
    current.progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
    assert current.percent == 94 and current.downloaded == 1_600_000_050


def test_progress_of_a_file_that_was_already_there():
    """In a retry, yt-dlp only says that it has finished, without the downloaded bytes."""
    current = Current({}, now=lambda: 0)
    current.progress({"status": "finished", "total_bytes": 800_000_000})
    assert current.percent == 90 and current.downloaded == 800_000_000
    current.progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
    assert current.percent == 94 and current.downloaded == 800_000_050


def test_time_left():
    clock = [100.0]
    current = Current({}, now=lambda: clock[0])
    current.progress(fragment(254, 1, 1))  # a resumed download: this part was already there
    assert current.left is None
    clock[0] += 2
    current.progress(fragment(260, 1, 1))
    assert current.left is None  # too soon to tell
    clock[0] += 98
    current.progress(fragment(508, 1, 1))
    assert current.left == 300
    current.progress(fragment(1270, 1, 1, "finished"))
    assert current.left is None


def test_a_failure_does_not_stop_the_queue(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + f'[ "$id" = {A} ] && {{ echo "ERROR: [youtube] {A}: Private video"; exit 1; }}' + FINISH)
    q = make()
    bad, good = q.add(A, "1080"), q.add(B, "1080")
    q.start()
    wait_until(lambda: status(q, good) == "done")
    job = q.store.get(bad)
    assert job["status"] == "error" and "private" in job["error"] and "Private video" in job["detail"]


def test_ending_without_a_file_is_an_error(make, fake_ytdlp, wait_until):
    fake_ytdlp("echo '[download] X does not pass filter (!is_live), skipping ..'")
    q = make()
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: status(q, job) == "error")
    assert "live" in q.store.get(job)["error"]


def test_cancelling_the_active_one_stops_ffmpeg_and_cleans_up(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + 'echo x > "$temp/a.part"; sleep 30 & echo ready; wait')
    q = make()
    q.start()
    job, after = q.add(A, "1080"), q.add(B, "1080")
    wait_until(lambda: "ready" in q.log())
    assert q.cancel(job) is True
    wait_until(lambda: status(q, job) == "cancelled")
    assert not (q.folder / ".vidfetch-tmp" / str(job)).exists()
    wait_until(lambda: status(q, after) == "downloading")


def test_cancel_a_queued_one_and_all(make):
    q = make()
    a, b, c = (q.add(v, "1080") for v in (A, B, C))
    assert q.cancel(b) is True and q.cancel(b) is False
    assert [j["id"] for j in q.snapshot()["queued"]] == [a, c]
    assert q.cancel_all() == 2
    assert q.snapshot()["queued"] == []


def test_a_restart_resumes_what_was_unfinished(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + 'echo x > "$temp/a.part"; echo ready; exec sleep 30')
    first = make()
    first.start()
    job, after = first.add(A, "1080"), first.add(B, "1080")
    wait_until(lambda: "ready" in first.log())
    first.stop()
    part = first.folder / ".vidfetch-tmp" / str(job) / "a.part"
    assert status(first, job) == "downloading" and part.exists()
    fake_ytdlp(OK + '[ "$id" = ' + A + ' ] && [ ! -f "$temp/a.part" ] && exit 1' + FINISH)
    second = make()
    second.start()
    wait_until(lambda: status(second, after) == "done")
    assert status(second, job) == "done"


def test_startup_removes_leftovers(make):
    q = make()
    waiting = q.add(A, "1080")
    tmp = q.folder / ".vidfetch-tmp"
    for name in (str(waiting), "999", "foreign"):
        (tmp / name).mkdir(parents=True)
    q.recover()
    assert sorted(p.name for p in tmp.iterdir()) == [str(waiting), "foreign"]


def test_repeated(make):
    q = make()
    (q.folder / "sub").mkdir()
    (q.folder / "sub" / f"Old [{A}].mp4").touch()
    (q.folder / f"Unfinished [{B}].mp4.part").touch()
    assert q.downloaded() == {A}
    q.add(C, "1080")
    assert q.waiting() == {C}
    assert q.add(C, "1080") is None


def test_playlist_skips_what_is_there(make):
    q = make()
    (q.folder / f"Old [{A}].mp4").touch()
    q.add(B, "1080")
    entries = [{"id": i, "title": f"T{i}", "channel": "K"} for i in (A, B, C)]
    assert q.add_many(entries, "720") == {"added": 1, "skipped": 2}
    last = q.snapshot()["queued"][-1]
    assert last["title"] == f"T{C}" and last["quality"] == "720"


def test_retry(make, fake_ytdlp, wait_until):
    fake_ytdlp("echo 'ERROR: x'; exit 1")
    q = make()
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: status(q, job) == "error")
    fake_ytdlp(OK + FINISH)
    assert q.retry(job) is True
    wait_until(lambda: status(q, job) == "done")
    assert q.retry(job) is False


def test_title_before_downloading(tmp_path, wait_until):
    q = DownloadQueue(Store(tmp_path / "v.db"), tmp_path, metadata=lambda _id: {"title": "Hello", "channel": "Me"})
    q.add(A, "1080")
    wait_until(lambda: q.snapshot()["queued"][0]["title"] == "Hello")


def test_ytdlp_is_updated_daily_when_idle(make, wait_until):
    clock, calls = [0.0], []
    q = make(update=lambda: calls.append(1), now=lambda: clock[0])
    q.start()
    clock[0] = 24 * 3600 - 1
    q.wake()
    assert calls == []
    clock[0] = 24 * 3600
    q.wake()
    wait_until(lambda: calls == [1])


def test_snapshot_is_json(make):
    q = make()
    q.add(A, "1080")
    json.dumps(q.snapshot())


NEW = '''
f="$home/Title [$id].mp4"; echo new > "$f"; echo "VFF $f"
'''


def test_downloading_again_replaces_the_old_file_at_the_end(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + NEW)
    q = make()
    old = q.folder / f"Title [{A}].mp4"
    old.write_text("old")
    q.start()
    job = q.add(A, "1080", again=True)
    wait_until(lambda: status(q, job) == "done")
    assert old.read_text() == "new\n" and q.store.get(job)["file"] == str(old)
    assert not list((q.folder / ".vidfetch-tmp").glob("*"))


@pytest.mark.parametrize("end", ["echo 'ERROR: HTTP Error 403'; exit 1", "echo ready; exec sleep 30"])
def test_the_old_file_survives_a_failed_or_cancelled_repeat(make, fake_ytdlp, wait_until, end):
    fake_ytdlp(OK + end)
    q = make()
    old = q.folder / f"Title [{A}].mp4"
    old.write_text("old")
    q.start()
    job = q.add(A, "1080", again=True)
    if "ready" in end:
        wait_until(lambda: "ready" in q.log())
        q.cancel(job)
    wait_until(lambda: status(q, job) in ("error", "cancelled"))
    assert old.read_text() == "old"


def test_recovers_when_the_database_cannot_be_written(make, fake_ytdlp, wait_until, monkeypatch, tmp_path):
    fake_ytdlp(f'echo $$ >> {tmp_path}/pids\n' + OK + f'[ $(wc -l < {tmp_path}/pids) = 1 ] && exec sleep 30' + FINISH)
    q = make(pause=0.05)
    real, full = q.store.update, [True]

    def update(job, **values):
        if full[0] and values.get("status") != "downloading":
            raise sqlite3.OperationalError("database or disk is full")
        real(job, **values)
    monkeypatch.setattr(q.store, "update", update)
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: q._current is None and (tmp_path / "pids").exists())
    first = int((tmp_path / "pids").read_text().split()[0])
    with pytest.raises(ProcessLookupError):
        os.kill(first, 0)
    full[0] = False
    wait_until(lambda: status(q, job) == "done")


class FakeJellyfin:
    enabled = True

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def refresh(self):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        if answer:
            raise answer


def test_files_are_placed_in_the_library(make, fake_ytdlp, wait_until, tmp_path):
    fake_ytdlp(OK + FINISH)
    q = make(library=Library(tmp_path / "videos", image=lambda _: b"", channel=lambda _: {}, today=lambda: "20270102"))
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: status(q, job) == "done")
    assert q.store.get(job)["file"] == str(
        q.folder / "Channel" / "Season 2027" / f"Channel - s2027e010201 - Title {A} [{A}].mp4")
    assert q.downloaded() == {A}


def test_jellyfin_is_told_once_the_queue_is_empty(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + FINISH)
    jellyfin = FakeJellyfin()
    q = make(jellyfin=jellyfin)
    jobs = [q.add(v, "1080") for v in (A, B, C)]
    q.start()
    wait_until(lambda: all(q.store.get(job)["library"] == "sent" for job in jobs))
    assert jellyfin.calls == 1 and q.snapshot()["jellyfin_error"] == ""


def test_a_failure_of_jellyfin_is_shown_and_tried_again(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + FINISH)
    clock = [0.0]
    jellyfin = FakeJellyfin(JellyfinError("Jellyfin is not responding."))
    q = make(jellyfin=jellyfin, now=lambda: clock[0])
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: q.snapshot()["jellyfin_error"])
    assert status(q, job) == "done" and q.store.get(job)["library"] == "pending"
    q.wake()
    clock[0] = 301
    q.wake()
    wait_until(lambda: q.store.get(job)["library"] == "sent")
    assert jellyfin.calls == 2 and q.snapshot()["jellyfin_error"] == ""


def test_without_jellyfin_nothing_is_pending(make, fake_ytdlp, wait_until):
    fake_ytdlp(OK + FINISH)
    q = make()
    q.start()
    job = q.add(A, "1080")
    wait_until(lambda: status(q, job) == "done")
    assert q.store.get(job)["library"] == ""


def test_opens_a_queue_from_version_1_3(tmp_path):
    path = tmp_path / "v.db"
    Store(path)
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE jobs DROP COLUMN library")
    db.execute("INSERT INTO jobs (video_id, quality, queued_at) VALUES ('x', '1080', 1)")
    db.commit()
    db.close()
    assert Store(path).queued()[0]["library"] == ""
