#!/bin/sh
# Starts as root to update yt-dlp, then runs the web as PUID:PGID so that the downloads belong to that user.
# If the container already starts without root, the user is left as it is.
set -u

PUID=${PUID:-1000}
PGID=${PGID:-1000}
DOWNLOADS=${VIDFETCH_DOWNLOAD_DIR:-/downloads}
CONFIG=${VIDFETCH_CONFIG_DIR:-/config}
COOKIES=${YTDLP_COOKIES_FILE:-/config/youtube_cookies.txt}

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

# YouTube changes often, so an update is tried first; without internet the web starts anyway.
if $root; then
    # With the home of root, so that nothing here is left with an owner the web cannot replace.
    HOME=/root XDG_CACHE_HOME=/root/.cache timeout 60 yt-dlp -U
    updated=$?
    mkdir -p "$DOWNLOADS" "$CONFIG"
else
    timeout 60 yt-dlp -U
    updated=$?
fi
[ "$updated" = 0 ] || echo "WARNING: yt-dlp could not be updated; the installed version is used."

make_writable "$DOWNLOADS" "downloads will fail"
make_writable "$CONFIG" "VidFetch cannot save anything there"
make_writable "$COOKIES" "yt-dlp cannot renew the cookies"

if $root; then
    exec setpriv --reuid "$PUID" --regid "$PGID" --clear-groups uvicorn app.main:app --host 0.0.0.0 --port 8080
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8080
