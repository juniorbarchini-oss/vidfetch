"""The queue: a thread that downloads the videos one at a time."""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.request
from collections import deque
from pathlib import Path

from app.services.errors import explain, problem
from app.services.jellyfin import Jellyfin, JellyfinError
from app.services.library import Library
from app.services.store import Store
from app.services.ytdlp import TEMP, download_cmd, picture

MINUTE, HOUR, DAY = 60, 3600, 24 * 3600
GB = 10**9
# How long the queue waits after each failure in a row.
WAITS = {
    "youtube": (30 * MINUTE, HOUR, 2 * HOUR, 4 * HOUR, 6 * HOUR),
    "network": (MINUTE, 5 * MINUTE, 15 * MINUTE, 30 * MINUTE, HOUR),
    # Before that if there is space, which it looks at every minute. But a quota may never have as much as it asks for.
    "disk": (HOUR,),
}
WAITS["folder"] = WAITS["network"]
TRIES = 5  # of the same video, each after a wait. Then the problem may be that video, and the others should go on
REJECTED_IN_A_ROW = 3  # videos with an error 403: it is no longer about one of them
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


def ytdlp_version() -> str:
    try:
        return subprocess.run(["yt-dlp", "--version"], capture_output=True, text=True, timeout=30, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def free_space(folder: Path) -> int | None:
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


class Current:
    """The running download. Its progress is not saved: it only matters while it lasts."""

    def __init__(self, job, now=time.monotonic):
        self.job = job
        self._now = now
        self._start = None  # when this file began, and how much of it was already there
        self._before = 0  # bytes of the files that are done
        self.process = None
        self.cancelled = False
        self.full = False  # stopped to leave space on the disk
        self.joining = False  # the picture and the sound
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
                 library: Library | None = None, jellyfin: Jellyfin | None = None, clock=time.time, wait=0, min_free=0,
                 free=free_space, look=5, version=lambda: ""):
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
        self._clock = clock
        self._wait = wait  # seconds between videos
        self._next_at = now()
        self._min_free = min_free  # bytes
        self._ask_free = free
        self._look = look  # seconds between two looks at the space
        self._ask_version = version
        self._version = ""
        self._outdated = False  # yt-dlp may need an update
        self._rejected = 0  # videos in a row
        self._hold = store.load("hold")  # why the queue is stopped, and until when
        if self._hold and not self._hold.get("until"):
            self._hold = None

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
            self.store.update(job, status="queued", error="", detail="", finished_at=None, tries=0, rejected=0,
                              queued_at=time.time_ns())
        self.wake()
        return True

    def retry_failed(self) -> int:
        with self._lock:
            count = self.store.retry_failed()
        self.wake()
        return count

    def resume(self) -> None:
        """Now, without waiting. If it fails again, the next wait is still the longer one."""
        with self._lock:
            if self._hold:
                self._set_hold({**self._hold, "until": 0, "need": 0})
        self.wake()

    def copies(self, video: str, keep: str) -> dict[str, list[int]]:
        """Other files of the same video, from the downloads folder, with what tells if they were replaced later."""
        found = {}
        for folder, folders, files in os.walk(self.folder):
            if TEMP in folders:
                folders.remove(TEMP)
            for name in files:
                path = os.path.join(folder, name)
                if (m := FILE.fullmatch(name)) and m[1] == video and path != keep:
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue  # a broken link, for example
                    found[os.path.relpath(path, self.folder)] = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
        return found

    def delete_copies(self, job: int) -> int | None:
        """Only those that were shown, and only while the new one is there."""
        with self._lock:
            found = self.store.get(job)
            if not found or found["status"] != "done" or not found["copies"] or not os.path.isfile(found["file"]):
                return None
            shown = json.loads(found["copies"])
            old = [name for name, mark in self.copies(found["video_id"], found["file"]).items() if shown.get(name) == mark]
            for name in old:
                os.unlink(self.folder / name)
                self._log.append(f"Deleted the old copy: {name}")
            self.store.update(job, copies="")
            return len(old)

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
                "paused": {name: self._hold[name] for name in ("kind", "until", "need")} if self._stopped() else None,
                "waiting": not active and self._now() < self._next_at,
                "failed": self.store.count_failed(),
                "free": self._free(),
                "ytdlp": self._version,
            }

    @staticmethod
    def _public(job):
        names = ("id", "video_id", "title", "channel", "quality", "picture", "status", "error", "detail", "finished_at", "library")
        return {**{name: job[name] for name in names}, "copies": sorted(json.loads(job["copies"] or "{}"))}

    # --- pauses ---

    def _free(self) -> int | None:
        return self._ask_free(self.folder)

    def _set_hold(self, hold):
        self._hold = hold
        self.store.save("hold", hold)

    def _pause_queue(self, kind, need=0):
        """"need" is the free space with which it goes on."""
        step = min(self._hold["step"] + 1, len(WAITS[kind]) - 1) if self._hold and self._hold["kind"] == kind else 0
        hold = {"kind": kind, "until": self._clock() + WAITS[kind][step], "need": need, "step": step}
        self._log.append(f"The queue is paused: {kind}")
        self._set_hold(hold)

    def _stopped(self) -> bool:
        if not self._hold or self._clock() >= self._hold["until"]:
            return False
        if self._hold["kind"] == "disk":
            free = self._free()
            return free is not None and free < self._hold["need"]
        return True

    def _writable(self) -> bool:
        try:
            (self.folder / TEMP).mkdir(exist_ok=True)
            for folder in (self.folder, self.folder / TEMP):
                with tempfile.TemporaryFile(dir=folder):
                    pass
            return True
        except OSError:
            return False

    def _nap(self) -> float:
        """Until there may be something to do."""
        times = [MINUTE]
        if self._now() < self._next_at:
            times.append(self._next_at - self._now())
        if self._hold and self._hold["until"] > self._clock():
            times.append(self._hold["until"] - self._clock())
        return max(min(times), 0.05)

    def _update_now(self):
        self._outdated = False
        self._updated = self._now()
        self._update()
        self._version = self._ask_version()

    def _watch_space(self, current, ended):
        """In its own thread, because joining the files can take minutes without a word."""
        while not ended.wait(self._look):
            free = self._free()
            # Joining the picture and the sound needs as much space again as what was downloaded.
            joins = "+" in (current.info.get("format_id") or "") and not current.joining
            need = self._min_free + (current.downloaded if joins else 0)
            if free is not None and free < need:
                with self._lock:
                    if not ended.is_set():
                        current.full = True
                        self._kill(current)
                return

    # --- the thread ---

    def _work(self):
        self._version = self._ask_version()
        while not self._stopping:
            self._bell.clear()
            try:
                if self._outdated and self._now() - self._updated >= HOUR:
                    self._update_now()
                self._outdated = False
                job = self._take()
                if job:
                    self._download(job)
                    continue
                if self._now() - self._updated >= DAY:
                    self._update_now()
                    continue
                self._tell_jellyfin()
            except Exception:
                traceback.print_exc()
                self._bell.wait(self._pause)  # a full disk, for example: without a pause this would spin
                continue
            self._bell.wait(self._nap())

    def _tell_jellyfin(self):
        """Once for the whole queue, because it scans everything."""
        if self.store.count_queued() and not self._stopped():
            return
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
            if not job or self._stopped() or self._now() < self._next_at:
                return None
            free = self._free()
            if self._min_free and free is not None and free < self._min_free:
                self._pause_queue("disk", self._min_free)
                return None
            self.store.update(job["id"], status="downloading")
            self._current = Current(job, self._now)
            return job

    def _download(self, job):
        current = self._current
        output, file, ended = deque(maxlen=60), "", threading.Event()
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
                if self._min_free:
                    threading.Thread(target=self._watch_space, args=(current, ended), daemon=True).start()
                for line in current.process.stdout:
                    file = self._read(current, line.strip(), output) or file
                code = current.process.wait()
                ended.set()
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
            ended.set()
            with self._lock:
                self._current = None
                self._next_at = self._now() + self._wait
                self._finish(job["id"], current, list(output), file)

    def _finish(self, job, current, output, file):
        # If the file reached its place it is complete, even if a stop was requested at the same time.
        if file:
            copies = self.copies(current.job["video_id"], file) if current.job["again"] else {}
            self.store.forget_copies(current.job["video_id"])  # only the last card offers to delete them
            self.store.update(job, status="done", file=file, finished_at=time.time(),
                              library="pending" if self.jellyfin.enabled else "", copies=json.dumps(copies) if copies else "")
            self._works()
        elif current.cancelled:
            self.store.update(job, status="cancelled", finished_at=time.time())
        elif self._stopping or self._back_to_queue(current, "disk" if current.full else problem(output)):
            return
        else:
            self.store.update(
                job, status="error", error=explain(output), detail="\n".join(output)[-4000:], finished_at=time.time())
            return  # what is already downloaded is useful for a retry
        self._clean(job)

    def _works(self):
        """YouTube answered, so the waits start again from the shortest."""
        self._rejected = 0
        if self._hold:
            self._set_hold(None)

    def _back_to_queue(self, current, kind) -> bool:
        """If the problem is not that video, it keeps its place and what was already downloaded."""
        job = current.job
        change = {"tries": job["tries"] + 1}
        again = job["tries"] < TRIES
        if kind == "disk":
            change = {}
            self._pause_queue("disk", max(self._free() or 0, self._min_free) + GB)  # so as not to stop again at once
        elif kind == "folder":
            if self._writable():
                return False  # it is only about this video
            change = {}
            self._pause_queue(kind)
        elif kind in WAITS and again:
            self._pause_queue(kind)
        elif kind == "rejected" and not job["rejected"]:
            change = {"rejected": 1}
            self._outdated = True
        elif kind == "rejected" and self._rejected + 1 >= REJECTED_IN_A_ROW and again:
            self._pause_queue("youtube")
        else:
            if kind == "rejected":
                self._rejected += 1
            elif kind is None:
                self._works()
            return False
        self.store.update(job["id"], status="queued", **change)
        return True

    def _read(self, current, line, output):
        """Returns the path of the video once it is in its place."""
        kind, _, rest = line.partition(" ")
        if kind == "VFP":
            current.progress(json.loads(rest))
        elif kind == "VFI":
            info = current.info = json.loads(rest)
            self.store.update(
                current.job["id"], title=info.get("title") or "", channel=info.get("channel") or info.get("uploader") or "",
                picture=picture(info))
        elif kind == "VFF":
            return rest
        elif line:
            current.joining = current.joining or line.startswith("[Merger]")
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
