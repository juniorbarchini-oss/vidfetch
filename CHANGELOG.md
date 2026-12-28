# Changelog

## 1.5.0 — 2026-12-28

- The queue pauses by itself when YouTube limits the connection, there is no internet, the folder cannot be written or the disk is almost full, instead of losing every video. It goes on by itself later, or when you press "Resume now".
- Waits 20 seconds between videos (`VIDFETCH_WAIT`).
- Shows the free space, and stops when less than 10 GB would be left (`VIDFETCH_MIN_FREE_GB`).
- "Retry all" for the videos that failed.
- After an error 403, tries that video again once, and updates `yt-dlp` first if it was not updated in the last hour.
- Clearer messages when YouTube limits the connection: they no longer ask for a cookies file.
- Shows the real quality of each video, such as 1080p VP9. "Best (4K)" is now "Best available".
- After "Download again", offers to delete the old copy if it is still there.
- Logo and icons for the browser tab and the home screen.

## 1.4.1 — 2026-12-28

- The progress bar no longer jumps to 90% at the start of long videos that YouTube sends in pieces.
- Shows how much has been downloaded and the time left.

## 1.4.0 — 2026-12-28

- Videos are organized for Jellyfin: a folder for each channel, a season for each year, and the title, description, date and pictures of each video.
- After downloading, Jellyfin is asked to update its library, with `JELLYFIN_URL` and `JELLYFIN_API_KEY`.
- **This changes where new videos are saved.** To keep them all together in one folder, as before, set `VIDFETCH_LAYOUT=flat`. Videos you already have are not moved, and are still recognized.

## 1.3.0 — 2026-12-28

- Download queue: add several links in a row. It survives restarts and updates, and resumes what was unfinished.
- New screen for computers, tablets and phones.
- The progress is a single bar that moves in place, instead of a log that grows without end.
- No separate "Analyze" step: the page says clearly when it is asking YouTube, when a video was added, and what went wrong.
- A playlist shows how many videos it has and asks before downloading. For a video inside a playlist, it asks which one you want.
- Tells you if you already have a video, and playlists skip the ones you have. Downloading again keeps your copy until the new one is ready; if the name or the format changes, both files stay.
- Qualities 1080p, 720p, 480p and best, up to 4K.
- Optional password with `VIDFETCH_PASSWORD`.
- A bookmark for computers and a shortcut for iPad and iPhone.
- The usual errors are explained in plain words, and you can retry.
- `yt-dlp` is also updated once a day, when nothing is downloading, and it no longer runs as root at any time.

## 1.2.0 — 2026-12-27

- Downloaded files no longer belong to root. The app runs as the user in `PUID` and `PGID`, 1000 and 1000 by default. If that user cannot write to the downloads folder, its owner is changed; what is already inside is left as it is.
- `yt-dlp` and Deno run as that user too. The container still starts as root, only to update `yt-dlp` and prepare the folders. It also works if you start it without root.
- A clear warning in the log when a folder cannot be written.
- The page, messages and documentation are now in English.

## 1.1.0 — 2026-12-27

- Tells you when there is a new version: it checks every 12 hours and with the "Check for updates" button.
- The container reports whether it is working, so that whatever updates it can go back if something fails.
- The Compose files use a fixed version, which is what Nucleus needs to update it.

## 1.0.0 — 2026-12-27

First public version.

- Downloads single YouTube videos and playlists, detected automatically.
- Choice of resolution up to 1080p, in H.264/AAC.
- Progress, log and cancellation from the page.
- `yt-dlp` is updated at startup; if that fails, the page works anyway.
- Optional YouTube cookies.
- Docker image published automatically after the tests pass.
