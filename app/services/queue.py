"""The queue: a thread that downloads the videos one at a time."""
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import traceback
import urllib.request
from collections import deque
from pathlib import Path

from app.services.errors import explain
from app.services.jellyfin import Jellyfin, JellyfinError
from app.services.library import Library
from app.services.store import Store
from app.services.ytdlp import TEMP, download_cmd

DAY = 24 * 3600
TELL_AGAIN = 300  # seconds, if Jellyfin does not answer
RECENT = 50
SHOWN = 100  # of the queue, on the page
FILE = re.compile(r".*\[([\w-]{11})\]\.(?:mp4|mkv|webm|m4v|mov)", re.ASCII | re.DOTALL)


def ask_metadata(video: str) -> dict:
    """Title and channel to show while it waits; the final ones arrive with the download."""
    url = f"https://www.youtube.com/oembed?format=json&url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3D{video}"
    with urllib.request.urlopen(url, timeout=10) as response:
        found = json.load(response)
    return {"title": found.get("title") or "", "channel": found.get("author_name") or ""}


def update_ytdlp() -> None:
    subprocess.run(["yt-dlp", "-U"], capture_output=True, timeout=60, check=False)


class Current:
    """The running download. Its progress is not saved: it only matters while it lasts."""

    def __init__(self, job, now=time.monotonic):
        self.job = job
        self._now = now
        self._start = None  # when this file began, and how much of it was already there
        self._before = 0  # bytes of the files that are done
        self.process = None
        self.cancelled = False
        self.info = {}
        self.files_done = 0
        self.percent = 0
        self.speed = None
        self.downloaded = 0
        self.left = None  # seconds

    def progress(self, data):
        finished = data.get("status") == "finished"
        size = data.get("downloaded_bytes") or (data.get("total_bytes") if finished else 0) or 0
        pieces = data.get("fragment_count") or 0
        if finished:
            done = total = 1
        elif pieces > 1:
            # The total is a guess that starts at the size of the first piece, so it would seem done at once.
            done, total = data.get("fragment_index") or 0, pieces
        else:
            done, total = size, data.get("total_bytes") or data.get("total_bytes_estimate")
        part = min(done / total, 1) if total else 0
        # The picture comes first and then the sound, which is much smaller.
        now = 90 * part if self.files_done == 0 else 90 + 9 * part
        self.percent = max(self.percent, int(now))
        self.speed = data.get("speed")
        self.downloaded = self._before + size
        self.left = self._time_left(part)
        if finished:
            self.files_done += 1
            self._before = self.downloaded
            self._start = self.left = None

    def _time_left(self, part):
        """From the average since this file began, because the speed of each moment changes a lot."""
        now = self._now()
        if self._start is None:
            self._start = now, part
        began, there = self._start
        if now - began < 5 or part <= there:
            return None
        return round((1 - part) * (now - began) / (part - there))


class DownloadQueue:
    def __init__(self, store: Store, folder: Path, metadata=ask_metadata, update=update_ytdlp, now=time.monotonic, pause=5,
                 library: Library | None = None, jellyfin: Jellyfin | None = None):
        self.store = store
        self.folder = Path(folder)
        self.library = library or Library(self.folder)
        self.jellyfin = jellyfin or Jellyfin("", "")
        self._jellyfin_error = ""
        self._tell_at = now()
        self._metadata = metadata
        self._update = update
        self._now = now
        self._pause = pause
        self._updated = now()  # the container already tries when it starts
        self._lock = threading.RLock()
        self._bell = threading.Event()
        self._stopping = False
        self._current: Current | None = None
        self._log = deque(maxlen=400)
        self._thread = None

    # --- life ---

    def start(self):
        self.recover()
        self._thread = threading.Thread(target=self._work, name="queue", daemon=True)
        self._thread.start()

    def stop(self):
        """What was being downloaded stays as it was, to resume it later."""
        with self._lock:
            self._stopping = True
            if self._current:
                self._kill(self._current)
        self.wake()
        if self._thread:
            self._thread.join(timeout=8)

    def wake(self):
        self._bell.set()

    def recover(self):
        self.store.requeue_unfinished()
        alive = {str(job["id"]) for job in self.store.queued()}
        temp = self.folder / TEMP
        for path in temp.iterdir() if temp.is_dir() else ():
            if path.name.isdecimal() and path.name not in alive:
                shutil.rmtree(path, ignore_errors=True)

    # --- what the page asks for ---

    def downloaded(self) -> set[str]:
        """What is on the disk decides: a deleted video can be downloaded again."""
        found = set()
        for folder, folders, files in os.walk(self.folder):
            if TEMP in folders:
                folders.remove(TEMP)
            found.update(m[1] for name in files if (m := FILE.fullmatch(name)))
        return found

    def waiting(self) -> set[str]:
        return self.store.waiting()

    def add(self, video: str, quality: str, again: bool = False) -> int | None:
        """None if it was already in the queue."""
        with self._lock:
            if video in self.waiting():
                return None
            [job] = self.store.add([{"id": video, "quality": quality, "again": again}])
        self.wake()
        threading.Thread(target=self._name, args=(job, video), daemon=True).start()
        return job

    def add_many(self, entries: list[dict], quality: str) -> dict:
        have = self.downloaded()
        with self._lock:
            have |= self.waiting()
            new = [{**entry, "quality": quality} for entry in entries if entry["id"] not in have]
            self.store.add(new)
        self.wake()
        return {"added": len(new), "skipped": len(entries) - len(new)}

    def cancel(self, job: int) -> bool:
        with self._lock:
            current = self._current
            if current and current.job["id"] == job:
                if current.cancelled:
                    return False
                current.cancelled = True
                self._kill(current)
                return True
            found = self.store.get(job)
            if not found or found["status"] != "queued":
                return False
            self.store.update(job, status="cancelled", finished_at=time.time())
            self._clean(job)
            return True

    def cancel_all(self) -> int:
        with self._lock:
            jobs = self.store.cancel_queued()
            for job in jobs:
                self._clean(job)
            active = self._current is not None and self.cancel(self._current.job["id"])
        return len(jobs) + active

    def retry(self, job: int) -> bool:
        with self._lock:
            found = self.store.get(job)
            if not found or found["status"] not in ("error", "cancelled") or found["video_id"] in self.waiting():
                return False
            self.store.update(job, status="queued", error="", detail="", finished_at=None, queued_at=time.time_ns())
        self.wake()
        return True

    def note(self, text: str) -> None:
        self._log.extend(line for line in text.splitlines() if line.strip())

    def log(self) -> list[str]:
        return list(self._log)

    def snapshot(self) -> dict:
        with self._lock:
            current = self._current
            active = None
            if current:
                active = {
                    **self._public(self.store.get(current.job["id"])),
                    "percent": current.percent, "speed": current.speed, "downloaded": current.downloaded,
                    "left": current.left, "cancelling": current.cancelled,
                }
            return {
                "active": active,
                "queued": [self._public(job) for job in self.store.queued(SHOWN)],
                "queued_total": self.store.count_queued(),
                "recent": [self._public(job) for job in self.store.recent(RECENT)],
                "jellyfin_error": self._jellyfin_error,
            }

    @staticmethod
    def _public(job):
        names = ("id", "video_id", "title", "channel", "quality", "status", "error", "detail", "finished_at", "library")
        return {name: job[name] for name in names}

    # --- the thread ---

    def _work(self):
        while not self._stopping:
            self._bell.clear()
            try:
                job = self._take()
                if job:
                    self._download(job)
                    continue
                if self._now() - self._updated >= DAY:
                    self._updated = self._now()
                    self._update()
                    continue
                self._tell_jellyfin()
            except Exception:
                traceback.print_exc()
                self._bell.wait(self._pause)  # a full disk, for example: without a pause this would spin
                continue
            self._bell.wait(60)

    def _tell_jellyfin(self):
        """Once for the whole queue, because it scans everything."""
        if not self.jellyfin.enabled or self._now() < self._tell_at or not self.store.library_pending():
            return
        try:
            self.jellyfin.refresh()
        except JellyfinError as exc:
            if str(exc) != self._jellyfin_error:
                self._log.append(f"WARNING: {exc}")
            self._jellyfin_error = str(exc)
            self._tell_at = self._now() + TELL_AGAIN
        else:
            self._jellyfin_error = ""
            self.store.library_sent()

    def _take(self):
        with self._lock:
            if self._stopping:
                return None
            # Nothing is running, so a job marked as such is one whose result could not be saved.
            self.store.requeue_unfinished()
            job = self.store.next()
            if job:
                self.store.update(job["id"], status="downloading")
                self._current = Current(job)
            return job

    def _download(self, job):
        current = self._current
        output, file = deque(maxlen=60), ""
        try:
            cmd = download_cmd(job["id"], job["video_id"], job["quality"], self.folder)
            with self._lock:
                if not current.cancelled and not self._stopping:
                    current.process = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                        start_new_session=True,  # so that ffmpeg can be stopped too
                    )
            if current.process:
                self._log.append(f"— {job['title'] or job['video_id']} —")
                for line in current.process.stdout:
                    file = self._read(current, line.strip(), output) or file
                code = current.process.wait()
                if file:
                    file = str(self.library.place(Path(file), job["video_id"], current.info))
                output.append(f"yt-dlp ended with code {code}")
        except Exception as exc:
            file = ""
            output.append(f"ERROR: {exc}")
            if current.process:
                self._kill(current)
                current.process.wait()
        finally:
            with self._lock:
                self._current = None
                self._finish(job["id"], current, list(output), file)

    def _finish(self, job, current, output, file):
        # If the file reached its place it is complete, even if a stop was requested at the same time.
        if file:
            self.store.update(job, status="done", file=file, finished_at=time.time(),
                              library="pending" if self.jellyfin.enabled else "")
        elif current.cancelled:
            self.store.update(job, status="cancelled", finished_at=time.time())
        elif self._stopping:
            return
        else:
            self.store.update(
                job, status="error", error=explain(output), detail="\n".join(output)[-4000:], finished_at=time.time())
            return  # what is already downloaded is useful for a retry
        self._clean(job)

    def _read(self, current, line, output):
        """Returns the path of the video once it is in its place."""
        kind, _, rest = line.partition(" ")
        if kind == "VFP":
            current.progress(json.loads(rest))
        elif kind == "VFI":
            info = current.info = json.loads(rest)
            self.store.update(
                current.job["id"], title=info.get("title") or "", channel=info.get("channel") or info.get("uploader") or "")
        elif kind == "VFF":
            return rest
        elif line:
            output.append(line)
            self._log.append(line)
        return None

    def _name(self, job, video):
        try:
            found = self._metadata(video)
        except (OSError, ValueError, AttributeError):
            return  # only decoration
        with self._lock:
            if found and not self.store.get(job)["title"]:
                self.store.update(job, title=found["title"], channel=found["channel"])

    def _clean(self, job):
        shutil.rmtree(self.folder / TEMP / str(job), ignore_errors=True)

    @staticmethod
    def _kill(current):
        process = current.process
        if not process or process.poll() is not None:
            return

        def send(sig):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass

        send(signal.SIGTERM)
        # If it resisted, it would leave the queue stuck.
        timer = threading.Timer(5, lambda: process.poll() is None and send(signal.SIGKILL))
        timer.daemon = True
        timer.start()
