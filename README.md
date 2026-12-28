# VidFetch

Download YouTube videos and playlists to your own server from a simple web page.
Paste a link, choose the quality, and the file is saved in the folder you choose, ready for Jellyfin, Plex or any player.

![VidFetch screen](docs/screenshot.png)

## What it does

- **Queue:** add several links in a row and close the page. Downloads go on, and resume if the server restarts.
- **Playlists and channels:** shows how many videos there are and asks first. Skips the ones you already have.
- **Quality:** 1080p, 720p or 480p in MP4 (H.264/AAC when available), which almost every device can play, or the best one in MKV, up to 4K.
- **Ready for Jellyfin:** a folder for each channel, with titles, descriptions, dates and pictures. It updates the library when it finishes.
- **Careful with YouTube and your disk:** waits between videos, and pauses by itself when YouTube limits the connection, there is no
  internet or the disk is almost full. It goes on later without losing anything.
- **Send from YouTube:** a bookmark for computers and a shortcut in the Share menu of iPad and iPhone.
- **Your user:** files belong to the user you choose, not to root.
- **Password:** optional.
- **Up to date:** updates `yt-dlp` at startup and once a day.

Only YouTube links are supported.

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

### Password

Without a password, anyone on your network can use VidFetch. To set one, create a `.env` file next to `docker-compose.yml`:

```text
VIDFETCH_PASSWORD='your password'
```

Apply it with `docker compose up -d`. Changing it closes every session.

If your Compose file is from version 1.2.0 or earlier, also add this line under `environment`:

```yaml
- VIDFETCH_PASSWORD=${VIDFETCH_PASSWORD:-}
```

> [!WARNING]
> Do not expose VidFetch to the internet, not even with a password. To use it away from home, connect through a VPN.

## Update

VidFetch asks GitHub every 12 hours whether there is a new version, and also when you press "Check for updates".
It sends no data about your installation. The page tells you, but it does not replace itself:

- **With [Nucleus](https://github.com/juniorbarchini-oss/nucleus):** it detects the new version and installs it with one button.
  If it does not start properly, it goes back to the previous one. The queue is kept and the current download is
  resumed.
- **By hand:** write the new version in `docker-compose.yml` and run:
  ```bash
  docker compose pull && docker compose up -d
  ```

## Usage

- If you open a video from a playlist, it asks whether you want only that video or all of them.
- File names end in `[ID]`. That is how it knows which videos you have, so keep it if you rename them.
- After "Download again", if the name or the format changed, the old copy stays. The page tells you and can delete it.
- "Best available" is saved in MKV, up to 4K when the video has it. Some TVs may not play it.
- Live streams can be downloaded once they have ended.
- Very long playlists and channels are limited to their first 2000 videos.
- The "Paste" button only appears over HTTPS or on `localhost`, because of a browser restriction.
- The bookmark and the shortcut are set up on the page itself, under "Send from YouTube".

## Jellyfin

Each channel is a series, and each year is a season:

```text
Channel/
  tvshow.nfo
  poster.jpg
  Season 2026/
    Channel - s2026e122701 - Title [ID].mp4
    Channel - s2026e122701 - Title [ID].nfo
    Channel - s2026e122701 - Title [ID]-thumb.jpg
```

The episode number is the month, the day and a counter.

1. In Jellyfin, add a library of type **Shows** with the downloads folder. Turn off all the metadata and image downloaders, so that it
   uses the files from VidFetch.
2. To update it when the queue is empty, create an API key in Jellyfin (Dashboard → API Keys) and add both lines to the `.env`
   file next to `docker-compose.yml`:
   ```text
   JELLYFIN_URL=http://SERVER-IP:8096
   JELLYFIN_API_KEY=your-key
   ```
   `localhost` does not work here, because it would be the VidFetch container itself.
3. Apply it with `docker compose up -d`.

If your Compose file is from version 1.3.0 or earlier, also add these lines under `environment`:

```yaml
- JELLYFIN_URL=${JELLYFIN_URL:-}
- JELLYFIN_API_KEY=${JELLYFIN_API_KEY:-}
```

If you prefer all the videos together in one folder, without those files, add `- VIDFETCH_LAYOUT=flat` there. Videos you already
have are not moved in either case.

## Configuration

| Variable | Use | Default |
|---|---|---|
| `PUID` | User that owns the downloaded files | `1000` |
| `PGID` | Group that owns the downloaded files | `1000` |
| `VIDFETCH_DOWNLOAD_DIR` | Downloads folder inside the container | `/downloads` |
| `VIDFETCH_WAIT` | Seconds between videos | `20` |
| `VIDFETCH_MIN_FREE_GB` | Downloads stop when less than this would be left on the disk. It is checked every few seconds; `0` turns it off | `10` |
| `VIDFETCH_LAYOUT` | `jellyfin` makes a folder for each channel; `flat` leaves all videos together | `jellyfin` |
| `JELLYFIN_URL` | Address of Jellyfin, to update its library | Not used |
| `JELLYFIN_API_KEY` | Jellyfin API key | Not used |
| `YTDLP_COOKIES_FILE` | YouTube cookies, optional | `/config/youtube_cookies.txt` |
| `VIDFETCH_PASSWORD` | Password to log in | No password |
| `VIDFETCH_DB` | Where the queue is saved | `/config/vidfetch.db` |
| `UPDATE_CHECK` | `false` turns off the check every 12 hours | `true` |

The cookies file gives access to your account: do not share it or upload it to any repository.

## Permissions

The container starts as root to prepare the folders, and then runs everything as `PUID:PGID`. If that user cannot write to the
downloads folder, `/config`, the queue or the cookies file, VidFetch changes the owner of that folder or file only. If it still
cannot write, it says so in the log:

```bash
docker compose logs
```

VidFetch does not change the folders of the channels or your videos. If you change `PUID` or `PGID`, or bring videos from
somewhere else, the log warns you when it cannot write to some channel folder. To fix it, run this on the server, with your
numbers and the path of your downloads:

```bash
sudo chown -R 1000:1000 /path/to/downloads
```

Files downloaded with version 1.1.0 or earlier still belong to root until you do this.

You can also start the container without root, with `user:` in the Compose file. Then `PUID` and `PGID` are not used, the
folders must already be writable by that user, and `yt-dlp` is only updated with each new version of VidFetch.

## If YouTube limits the connection

After many downloads, YouTube may answer "too many requests" or ask to prove that you are not a robot. The queue pauses and tries
again after 30 minutes, then after longer and longer waits, up to 6 hours. It usually passes by itself. If it happens often, raise
`VIDFETCH_WAIT`.

If it does not pass, the `yt-dlp.conf` of the next section has also helped with this. YouTube may then offer fewer formats.

A cookies file from your account may help too, but YouTube could also limit that account. Leave it as the last resort.

## If YouTube rejects the downloads (error 403)

VidFetch tries again once by itself, and first updates `yt-dlp` if it was not updated in the last hour. After three videos in a row, the queue
pauses as above. If it still fails:

1. Create `yt-dlp.conf` in the folder that you mounted at `/config`, with this content:
   ```text
   --extractor-args "youtube:player-client=mweb,web_embedded,tv"
   ```
2. Add this line to `volumes`, with the path of that folder, and keep the others:
   ```yaml
   - ./config/yt-dlp.conf:/etc/yt-dlp.conf:ro
   ```
3. Apply the change:
   ```bash
   docker compose up -d
   ```

## Next steps

- Following channels and getting notified about new videos.

## Development

With Python 3.12:

```bash
pip install -r requirements-dev.txt && pytest
```

To open the app at `http://localhost:8080`, with `yt-dlp` and FFmpeg installed:

```bash
uvicorn app.main:app --port 8080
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
