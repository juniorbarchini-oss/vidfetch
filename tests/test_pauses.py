"""The queue stops by itself when the problem is not one video, and goes on later."""
import json
import sqlite3
import time

import pytest

from app.services.library import Library
from app.services.queue import GB, DownloadQueue
from app.services.store import Store

A, B, C, D = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd"
START = r'''
[ "$1" = -U ] && exit 0
for a in "$@"; do case "$a" in home:*) home=${a#home:};; temp:*) temp=${a#temp:};; esac; url=$a; done
id=${url##*=}; mkdir -p "$temp" "$home"; echo "$id" >> "$home/../../../order.log"
echo "VFI {\"title\": \"Title $id\", \"channel\": \"Channel\", \"width\": 1920, \"height\": 1080, \"vcodec\": \"vp09.00.40.08\"}"
'''
GOOD = 'f="$home/Title [$id].mp4"; echo video > "$f"; echo "VFF $f"\n'
LIMITED = """echo 'WARNING: Unable to download webpage: HTTP Error 429: Too Many Requests'
echo "ERROR: [youtube] $id: Sign in to confirm you're not a bot"; exit 1
"""
OFFLINE = "echo 'ERROR: Failed to resolve www.youtube.com'; exit 1\n"
DENIED = "[ \"$1\" = -U ] && exit 0\necho 'ERROR: unable to open for writing: [Errno 13] Permission denied: x'; exit 1\n"
FORBIDDEN = "echo 'ERROR: unable to download video data: HTTP Error 403: Forbidden'; exit 1\n"


class World:
    """The time and the disk, moved by hand."""

    def __init__(self):
        self.time, self.free, self.updates = 1000.0, 100 * GB, 0

    def update(self):
        self.updates += 1


@pytest.fixture
def world():
    return World()


@pytest.fixture
def make(tmp_path, world):
    made = []

    def build(**kwargs):
        folder = tmp_path / "videos"
        folder.mkdir(exist_ok=True)
        queue = DownloadQueue(
            Store(tmp_path / "v.db"), folder, metadata=lambda _id: {}, library=Library(folder, layout="flat"),
            now=lambda: world.time, clock=lambda: world.time, free=lambda _folder: world.free, update=world.update,
            look=0.05, **kwargs)
        made.append(queue)
        return queue
    yield build
    for queue in made:
        queue.stop()


def order(queue):
    log = queue.folder / "order.log"
    return log.read_text().split() if log.exists() else []


def status(queue, job):
    with queue._lock:
        return queue.store.get(job)["status"]


def paused(queue):
    return queue.snapshot()["paused"]


def test_when_youtube_limits_nothing_is_lost(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + LIMITED)
    q = make()
    jobs = [q.add(v, "1080") for v in (A, B, C)]
    q.start()
    wait_until(lambda: paused(q))
    assert paused(q) == {"kind": "youtube", "until": 1000 + 1800, "need": 0}
    assert [status(q, job) for job in jobs] == ["queued"] * 3 and order(q) == [A]
    world.time += 1799
    q.wake()
    assert order(q) == [A]
    world.time += 1
    q.wake()
    wait_until(lambda: paused(q))
    assert order(q) == [A, A] and paused(q)["until"] == world.time + 3600  # longer each time
    fake_ytdlp(START + GOOD)
    world.time += 3600
    q.wake()
    wait_until(lambda: status(q, jobs[2]) == "done")
    assert order(q) == [A, A, A, B, C] and paused(q) is None and q.store.load("hold") is None


def test_resume_now(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + LIMITED)
    q = make()
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: paused(q))
    fake_ytdlp(START + GOOD)
    q.resume()
    wait_until(lambda: status(q, job) == "done")


def test_the_pause_survives_a_restart(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + LIMITED)
    first = make()
    job = first.add(A, "1080")
    first.start()
    wait_until(lambda: paused(first))
    first.stop()
    fake_ytdlp(START + GOOD)
    second = make()
    second.start()
    assert paused(second)["kind"] == "youtube" and order(second) == [A]
    world.time += 1800
    second.wake()
    wait_until(lambda: status(second, job) == "done")


def test_a_video_that_always_fails_does_not_block_the_rest(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + f'[ "$id" = {A} ] && {{ ' + OFFLINE.strip() + "; }\n" + GOOD)
    q = make()
    bad, good = q.add(A, "1080"), q.add(B, "1080")
    q.start()
    for tries in range(1, 6):
        wait_until(lambda: paused(q) and q.store.get(bad)["tries"] == tries)
        world.time += 3600
        q.wake()
    wait_until(lambda: status(q, good) == "done")
    assert status(q, bad) == "error" and "connection" in q.store.get(bad)["error"]


def test_an_error_of_one_video_does_not_pause(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + f'[ "$id" = {A} ] && {{ echo "ERROR: Private video"; exit 1; }}\n' + GOOD)
    q = make()
    bad, good = q.add(A, "1080"), q.add(B, "1080")
    q.start()
    wait_until(lambda: status(q, good) == "done")
    assert status(q, bad) == "error" and paused(q) is None


def test_after_403_it_updates_and_tries_once_more(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + f'[ $(grep -c "$id" "$home/../../../order.log") = 1 ] && {{ ' + FORBIDDEN.strip() + "; }\n" + GOOD)
    q = make()
    world.time += 3600  # it was not updated just now
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: status(q, job) == "done")
    assert order(q) == [A, A] and world.updates == 1


def test_many_403_pause_the_queue(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + FORBIDDEN)
    q = make()
    jobs = [q.add(v, "1080") for v in (A, B, C, D)]
    q.start()
    wait_until(lambda: paused(q))
    assert [status(q, job) for job in jobs] == ["error", "error", "queued", "queued"]
    assert order(q) == [A, A, B, B, C, C]


def test_waits_between_videos(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + GOOD)
    q = make(wait=20)
    first, second = q.add(A, "1080"), q.add(B, "1080")
    q.start()
    wait_until(lambda: status(q, first) == "done")
    q.wake()
    assert q.snapshot()["waiting"] is True and order(q) == [A]
    world.time += 20
    q.wake()
    wait_until(lambda: status(q, second) == "done")


def test_does_not_start_without_space(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + GOOD)
    world.free = 9 * GB
    q = make(min_free=10 * GB)
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: paused(q))
    assert paused(q) == {"kind": "disk", "until": 1000 + 3600, "need": 10 * GB} and order(q) == []
    q.resume()  # there is still no space
    wait_until(lambda: q._hold["need"])
    assert order(q) == []
    world.free = 11 * GB
    q.wake()
    wait_until(lambda: status(q, job) == "done")


def test_stops_before_filling_the_disk(make, fake_ytdlp, wait_until, world):
    line = 'VFP {"status": "downloading", "downloaded_bytes": 3000000000, "total_bytes": 9000000000}'
    fake_ytdlp(START + "echo 'VFI {\"format_id\": \"137+140\"}'\n" + f"while true; do echo '{line}'; sleep 0.05; done")
    q = make(min_free=10 * GB)
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: (q.snapshot()["active"] or {}).get("downloaded"))
    world.free, world.time = 12 * GB, world.time + 10  # joining the files would need another 3
    wait_until(lambda: paused(q))
    assert status(q, job) == "queued" and paused(q)["kind"] == "disk"
    assert (q.folder / ".vidfetch-tmp" / str(job)).exists()  # to go on from there
    world.free = 12.5 * GB
    assert paused(q)
    world.free = 14 * GB
    assert paused(q) is None


def test_retry_all(make):
    q = make()
    ids = [q.add(v, "1080") for v in (A, B, C, D)]
    for job in ids[:3]:
        q.store.update(job, status="error", error="x", finished_at=1)
    q.store.update(ids[3], status="done", finished_at=1)
    again = q.add(A, "1080")  # already asked for again
    assert q.snapshot()["failed"] == 2
    assert q.retry_failed() == 2 and q.snapshot()["failed"] == 0
    assert [job["id"] for job in q.store.queued()] == [again, ids[1], ids[2]]


def test_real_quality(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + GOOD)
    q = make()
    job = q.add(A, "max")
    q.start()
    wait_until(lambda: status(q, job) == "done")
    assert q.snapshot()["recent"][0]["picture"] == "1080p VP9"


def test_old_copies(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + GOOD)
    q = make()
    old, other = q.folder / f"Old name [{A}].mkv", q.folder / f"Other [{B}].mkv"
    old.touch()
    other.touch()
    q.start()
    job = q.add(A, "1080", again=True)
    wait_until(lambda: status(q, job) == "done")
    assert q.snapshot()["recent"][0]["copies"] == [old.name] and old.exists()
    later = q.folder / f"Later [{A}].mkv"
    later.touch()  # not shown, so not deleted
    assert q.delete_copies(job) == 1
    assert not old.exists() and other.exists() and later.exists() and (q.folder / f"Title {A} [{A}].mp4").exists() is False
    assert (q.folder / f"Title [{A}].mp4").exists()
    assert q.delete_copies(job) is None and q.snapshot()["recent"][0]["copies"] == []


def test_the_old_copy_stays_if_the_new_one_is_gone(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + GOOD)
    q = make()
    old = q.folder / f"Old name [{A}].mkv"
    old.touch()
    q.start()
    job = q.add(A, "1080", again=True)
    wait_until(lambda: status(q, job) == "done")
    (q.folder / f"Title [{A}].mp4").unlink()
    assert q.delete_copies(job) is None and old.exists()


def test_opens_a_queue_from_version_1_4(tmp_path):
    db = sqlite3.connect(tmp_path / "v.db")
    db.execute("""CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL DEFAULT '', quality TEXT NOT NULL, again INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
        file TEXT NOT NULL DEFAULT '', library TEXT NOT NULL DEFAULT '', queued_at INTEGER NOT NULL, finished_at REAL)""")
    db.execute(f"INSERT INTO jobs (video_id, quality, queued_at, status, finished_at) VALUES ('{A}', '1080', 1, 'error', 1)")
    db.commit()
    db.close()
    q = DownloadQueue(Store(tmp_path / "v.db"), tmp_path, metadata=lambda _id: {})
    json.dumps(q.snapshot())
    assert q.snapshot()["recent"][0]["copies"] == [] and q.retry_failed() == 1


def test_a_copy_that_was_replaced_is_not_old(make, fake_ytdlp, wait_until):
    """MP4, then MKV, then MP4 again: the card of the MKV must not delete the new MP4."""
    q = make()
    q.start()

    def download(extension):
        fake_ytdlp(START + GOOD.replace("mp4", extension))
        job = q.add(A, "1080", again=True)
        wait_until(lambda: status(q, job) == "done")
        return job
    download("mp4")
    mkv = download("mkv")
    assert q.store.get(mkv)["copies"]
    before = q.store.get(mkv)["copies"]
    download("mp4")
    assert q.store.get(mkv)["copies"] == ""  # only the last card offers it
    q.store.update(mkv, copies=before)
    assert q.delete_copies(mkv) == 0
    assert (q.folder / f"Title [{A}].mp4").exists() and (q.folder / f"Title [{A}].mkv").exists()


def test_tries_again_even_if_the_space_never_comes(make, fake_ytdlp, wait_until, world):
    """A small disk or a quota may never have the space that is asked for."""
    fake_ytdlp(START + "echo 'ERROR: unable to write data: [Errno 28] No space left on device'; exit 1")
    world.free = 10.1 * GB
    q = make(min_free=10 * GB)
    q.add(A, "1080")
    q.start()
    wait_until(lambda: paused(q))
    world.free = 10.8 * GB
    assert paused(q)
    world.time += 3601
    q.wake()
    wait_until(lambda: len(order(q)) == 2)


@pytest.mark.parametrize("temp_exists", [False, True])
def test_a_folder_that_cannot_be_written_pauses(make, fake_ytdlp, wait_until, world, temp_exists):
    fake_ytdlp(DENIED)
    q = make()
    jobs = [q.add(v, "1080") for v in (A, B)]
    if temp_exists:
        (q.folder / ".vidfetch-tmp").mkdir()  # still writable, but the finished video has to go to the folder
    q.folder.chmod(0o555)
    try:
        q.start()
        for _ in range(8):  # more than the tries of a video
            wait_until(lambda: paused(q))
            assert paused(q)["kind"] == "folder" and [status(q, job) for job in jobs] == ["queued"] * 2
            world.time += 3601
            q.wake()
            wait_until(lambda: q._hold["until"] > world.time)
    finally:
        q.folder.chmod(0o755)


def test_a_permission_of_one_video_does_not_stop_the_others(make, fake_ytdlp, wait_until):
    fake_ytdlp(DENIED)
    q = make()
    jobs = [q.add(v, "1080") for v in (A, B)]
    q.start()
    wait_until(lambda: [status(q, job) for job in jobs] == ["error"] * 2)
    assert paused(q) is None


def test_checks_the_space_without_any_output(make, fake_ytdlp, wait_until, world):
    """Joining the files can take minutes without a word. What is left then is the reserve, not twice the download."""
    line = 'VFP {"status": "finished", "downloaded_bytes": 3000000000, "total_bytes": 3000000000}'
    fake_ytdlp(START + "echo 'VFI {\"format_id\": \"137+140\"}'\n" + f"sleep 0.2; echo '[Merger] x'; echo '{line}'; echo '[Merger] Merging formats into x'; sleep 60")
    q = make(min_free=10 * GB)
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: q._current and q._current.joining)
    world.free = 11 * GB
    time.sleep(0.3)
    assert status(q, job) == "downloading"
    world.free = 9 * GB
    wait_until(lambda: paused(q))
    assert paused(q)["kind"] == "disk" and status(q, job) == "queued"


def test_a_video_in_one_file_needs_no_space_to_join(make, fake_ytdlp, wait_until, world):
    line = 'VFP {"status": "downloading", "downloaded_bytes": 1400000000, "total_bytes": 1500000000}'
    fake_ytdlp(START + f"echo 'VFI {{\"format_id\": \"18\"}}'; echo '{line}'; sleep 0.5\n" + GOOD)
    world.free = 10.6 * GB
    q = make(min_free=10 * GB)
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: status(q, job) == "done")


def test_a_pause_without_a_date_does_not_break_the_queue(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + GOOD)
    make().store.save("hold", {"kind": "disk", "until": None, "need": 10**15, "step": 0})
    q = make()
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: status(q, job) == "done")


def test_a_broken_link_is_not_a_copy(make, fake_ytdlp, wait_until):
    fake_ytdlp(START + GOOD)
    q = make()
    link = q.folder / f"Link [{A}].mkv"
    link.symlink_to(q.folder / "nowhere")
    q.start()
    job = q.add(A, "1080", again=True)
    wait_until(lambda: status(q, job) == "done")
    assert q.snapshot()["recent"][0]["copies"] == [] and link.is_symlink()


def test_does_not_spin_after_a_pause_with_nothing_to_do(make, fake_ytdlp, wait_until, world):
    fake_ytdlp(START + LIMITED)
    q = make()
    job = q.add(A, "1080")
    q.start()
    wait_until(lambda: paused(q))
    assert q._nap() == 60
    q.cancel(job)
    world.time += 1790
    assert q._nap() == 10
    world.time += 100
    assert q._nap() == 60
