# Changelog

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
