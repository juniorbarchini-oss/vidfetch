# VidFetch

Download YouTube videos and playlists to your own server from a simple web page.
Paste a link, choose the resolution, and the file is saved in the folder you choose, ready for Jellyfin, Plex or any player.

![VidFetch screen](docs/screenshot.png)

## What it does

- Detects whether the link is a video or a playlist.
- Downloads MP4 (H.264/AAC) up to 1080p, a format that almost every device can play.
- Shows the progress and lets you cancel.
- Saves the files as the user you choose, not as root.
- Updates `yt-dlp` every time it starts.

Only YouTube links are supported.

> [!WARNING]
> VidFetch has no password. Use it on your local network or through a VPN, and do not expose it to the internet.

## Install

You need Docker with Docker Compose.

1. Download [`docker-compose.yml`](docker-compose.yml) to a folder on the server. On ZimaOS or CasaOS, use
   [`docker-compose.zimaos.yml`](docker-compose.zimaos.yml) and save it as `docker-compose.yml`.
2. If you want, change the downloads folder: it is the left side of the line that ends in `:/downloads`.
3. If your user is not `1000:1000`, change `PUID` and `PGID`. To see yours, run on the server:
   ```bash
   id
   ```
4. Start it:
   ```bash
   docker compose up -d
   ```
5. Open `http://SERVER-IP:8080`.

## Update

VidFetch asks GitHub every 12 hours whether there is a new version, and also when you press "Check for updates".
It sends no data about your installation. The page tells you, but it does not replace itself:

- **With [Nucleus](https://github.com/juniorbarchini-oss/nucleus):** it detects the new version and installs it with one button.
  If it does not start properly, it goes back to the previous one. Wait until nothing is downloading, because an update
  interrupts downloads.
- **By hand:** write the new version in `docker-compose.yml` and run:
  ```bash
  docker compose pull && docker compose up -d
  ```

## Usage

- A video opened from a playlist downloads only that video. To download all of it, choose the "Full playlist" mode.
- Files are saved as `Title [ID].mp4`.
- The "Paste" button only appears over HTTPS or on `localhost`, because of a browser restriction.

## Configuration

| Variable | Use | Default |
|---|---|---|
| `PUID` | User that owns the downloaded files | `1000` |
| `PGID` | Group that owns the downloaded files | `1000` |
| `VIDFETCH_DOWNLOAD_DIR` | Downloads folder inside the container | `/downloads` |
| `YTDLP_COOKIES_FILE` | YouTube cookies, optional | `/config/youtube_cookies.txt` |
| `UPDATE_CHECK` | `false` turns off the check every 12 hours | `true` |

The cookies file gives access to your account: do not share it or upload it to any repository.

## Permissions

The container starts as root to update `yt-dlp`, and then runs everything as `PUID:PGID`. If that user cannot write to the
downloads folder, the `/config` folder or the cookies file, VidFetch changes the owner of that folder or file only. If it still
cannot write, it says so in the log:

```bash
docker compose logs
```

Files downloaded with version 1.1.0 or earlier still belong to root. VidFetch does not change them.

You can also start the container without root, with `user:` in the Compose file. Then `PUID` and `PGID` are not used, the
folders must already be writable by that user, and `yt-dlp` is only updated with each new version of VidFetch.

## If YouTube blocks the downloads (error 403)

1. Restart the container to update `yt-dlp`:
   ```bash
   docker compose restart
   ```
2. If it still fails, create `yt-dlp.conf` in the folder that you mounted at `/config`, with this content:
   ```text
   --extractor-args "youtube:player-client=mweb,web_embedded,tv"
   ```
3. Add this line to `volumes`, with the path of that folder, and keep the others:
   ```yaml
   - ./config/yt-dlp.conf:/etc/yt-dlp.conf:ro
   ```
4. Apply the change:
   ```bash
   docker compose up -d
   ```

## Next steps

- A download queue that survives restarts, and an optional password.
- Folders, details and thumbnails for Jellyfin.
- Following channels and getting notified about new videos.

## Development

With Python 3.12:

```bash
pip install -r requirements-dev.txt && pytest
```

To build the image from the code and check it with real containers:

```bash
docker build -t vidfetch . && tests/image.sh vidfetch
```

## Legal notice

Download only your own content or content you have permission to save, and respect copyright and the YouTube terms of service.
This project is not affiliated with YouTube or Google.

## License

[MIT](LICENSE). The Docker image includes third-party programs with their own licenses, among them
[yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org) and [Deno](https://deno.com).
