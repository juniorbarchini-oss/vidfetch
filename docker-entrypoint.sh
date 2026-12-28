#!/bin/sh
# Starts as root to prepare the folders, then runs yt-dlp and the web as PUID:PGID so that the downloads belong to that user.
# If the container already starts without root, the user is left as it is.
set -u

PUID=${PUID:-1000}
PGID=${PGID:-1000}
DOWNLOADS=${VIDFETCH_DOWNLOAD_DIR:-/downloads}
CONFIG=${VIDFETCH_CONFIG_DIR:-/config}
COOKIES=${YTDLP_COOKIES_FILE:-/config/youtube_cookies.txt}
DB=${VIDFETCH_DB:-/config/vidfetch.db}

for id in "$PUID" "$PGID"; do
    case $id in
        '' | *[!0-9]*)
            echo "ERROR: PUID and PGID must be numbers, such as 1000."
            exit 1
            ;;
    esac
done

if [ "$(id -u)" = 0 ]; then
    root=true
    as_user() { setpriv --reuid "$PUID" --regid "$PGID" --clear-groups "$@"; }
else
    root=false
    as_user() { "$@"; }
fi

can_write() {
    # shellcheck disable=SC2016
    as_user sh -c '[ -w "$1" ] && { [ ! -d "$1" ] || [ -x "$1" ]; }' sh "$1"
}

# Changes the owner of that folder or file only, never of what is inside.
make_writable() {
    [ -e "$1" ] || return 0
    can_write "$1" && return 0
    if $root; then
        chown "$PUID" "$1" 2>/dev/null
        can_write "$1" && return 0
        echo "WARNING: user $PUID:$PGID cannot write to $1, so $2. Check its permissions on the host."
    else
        echo "WARNING: user $(id -u):$(id -g) cannot write to $1, so $2. Check its permissions on the host."
    fi
}

if $root; then mkdir -p "$DOWNLOADS" "$CONFIG"; fi
make_writable "$DOWNLOADS" "downloads will fail"
make_writable "$DOWNLOADS/.vidfetch-tmp" "downloads will fail"
# shellcheck disable=SC2016
as_user sh -c '
    count=0
    for nfo in "$1"/*/tvshow.nfo; do
        for folder in "${nfo%/*}" "${nfo%/*}/Season "*; do
            if [ -d "$folder" ] && ! [ -w "$folder" ]; then count=$((count + 1)); first=${first:-$folder}; fi
        done
    done
    [ $count = 0 ] || echo "WARNING: user $2 cannot write to $count channel folders, so their new videos will fail. For example: $first. See Permissions in the README."
' sh "$DOWNLOADS" "$($root && echo "$PUID:$PGID" || echo "$(id -u):$(id -g)")"
make_writable "$CONFIG" "the queue cannot be saved"
make_writable "$DB" "the queue cannot be saved"
make_writable "$COOKIES" "yt-dlp cannot renew the cookies"
if $root; then chown "$PUID" /opt/yt-dlp /opt/yt-dlp/yt-dlp 2>/dev/null; fi

# YouTube changes often, so an update is tried first; without internet the web starts anyway.
as_user timeout 60 yt-dlp -U || echo "WARNING: yt-dlp could not be updated; the installed version is used."

# The page asks for the progress all the time, so logging each request would fill the log.
# With exec, uvicorn gets the signals. The limit is for requests that do not end: Docker waits 10 s.
set -- uvicorn app.main:app --host 0.0.0.0 --port 8080 --timeout-graceful-shutdown 2 --no-access-log
if $root; then
    exec setpriv --reuid "$PUID" --regid "$PGID" --clear-groups "$@"
fi
exec "$@"
