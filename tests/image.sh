#!/bin/bash
# Checks a built image with real containers: tests/image.sh IMAGE. Needs Docker and sudo.
# Each case uses a new temporary folder and nothing is deleted afterwards.
set -euo pipefail

image=$1
name=vidfetch-check
work=

fail() { echo "FAILED: $*"; docker logs $name || true; exit 1; }
same() { [ "$2" = "$3" ] || fail "$1: expected '$3', got '$2'"; echo "ok: $1 ($2)"; }
logged() { docker logs $name 2>&1 | grep -F "$1" >/dev/null || fail "the log does not say '$1'"; echo "ok: the log says '$1'"; }
silent() { ! docker logs $name 2>&1 | grep -F "cannot write" || fail "unexpected warning"; echo "ok: no permission warnings"; }
owner() { sudo stat -c %u:%g "$1"; }

# Folders and files made by root, as version 1.1.0 left them.
folders() {
    work=$(mktemp -d)
    chmod 755 "$work"
    sudo mkdir -p "$work/downloads/old" "$work/config"
    sudo touch "$work/downloads/old.mp4" "$work/config/youtube_cookies.txt"
    sudo chmod 600 "$work/config/youtube_cookies.txt"
}

run() {
    docker rm -f $name >/dev/null 2>&1 || true
    docker run -d --name $name -v "$work/config:/config" "$@" "$image" >/dev/null
    local state=
    for _ in $(seq 60); do
        state=$(docker inspect -f '{{.State.Health.Status}}' $name)
        [ "$state" = healthy ] && break
        sleep 1
    done
    same "health" "$state" healthy
}

# The first process has to be uvicorn itself, or it would not get the signals.
process() {
    docker exec $name cat /proc/1/cmdline | tr '\0' ' ' | grep 'uvicorn app.main:app' >/dev/null || fail "process 1 is not uvicorn"
    same "user of uvicorn" "$(docker exec $name awk '/^(Uid|Gid):/ {printf "%s ", $2}' /proc/1/status)" "$1 $2 "
}

tools() {
    docker exec -u "$1" $name deno --version
    docker exec -u "$1" $name yt-dlp --version
    docker exec -u "$1" $name sh -c 'mkdir -p "$DENO_DIR" "$XDG_CACHE_HOME/yt-dlp" && touch "$DENO_DIR/x" "$XDG_CACHE_HOME/yt-dlp/x"' \
        || fail "$1 cannot write to its cache"
    echo "ok: deno, yt-dlp and the cache work as $1"
}

check_user() { # USER:GROUP, and the options that choose them
    local user=$1; shift
    echo "== $user, without internet"
    folders
    run --network none -v "$work/downloads:/downloads" "$@"
    logged "yt-dlp could not be updated"
    silent
    process "${user%:*}" "${user#*:}"
    tools "$user"
    same "owner of /downloads" "$(owner "$work/downloads")" "${user%:*}:0"
    same "what was inside is not touched" "$(owner "$work/downloads/old") $(owner "$work/downloads/old.mp4")" "0:0 0:0"
    docker exec -u "$user" $name sh -c 'echo x >> /config/youtube_cookies.txt && touch /config/new' || fail "/config is not writable"
    echo "ok: /config and the cookies are writable"

    echo "== $user, a download through the app"
    run --network none -v "$work/downloads:/downloads" -v "$PWD/tests/fake-yt-dlp.sh:/opt/yt-dlp/yt-dlp:ro" "$@"
    docker exec $name curl -fsS -H 'Content-Type: application/json' -H 'X-VidFetch: 1' \
        -d '{"url": "https://youtu.be/dQw4w9WgXcQ"}' http://127.0.0.1:8080/api/add
    echo
    sleep 5
    same "owner of the new video" "$(owner "$work/downloads/A_ Channel/Season 2026/A_ Channel - s2026e122701 - Bread & _butter_ [dQw4w9WgXcQ].mp4")" "$user"
    sudo chown 0:0 "$work/downloads/A_ Channel/Season 2026"
    same "owner of the queue" "$(owner "$work/config/vidfetch.db")" "$user"
    docker restart $name >/dev/null
    sleep 3
    logged "cannot write to 1 channel folders"
    docker exec $name curl -fsS http://127.0.0.1:8080/api/jobs | grep '"status":"done"' >/dev/null || fail "the queue was lost"
    echo "ok: the queue survives a restart"
}

check_user 1000:1000
check_user 1234:2345 -e PUID=1234 -e PGID=2345

echo "== started without root"
folders
sudo chown 1500:1500 "$work/downloads" "$work/config" "$work/config/youtube_cookies.txt"
run --network none --user 1500:1500 -e VIDFETCH_PASSWORD=secret -v "$work/downloads:/downloads"
process 1500 1500
same "answer without the password" "$(docker exec $name curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/api/jobs)" 401
silent
tools 1500:1500

echo "== a folder that cannot be written"
folders
run --network none -v "$work/downloads:/downloads:ro"
logged "WARNING: user 1000:1000 cannot write to /downloads"
process 1000 1000

echo "== with internet, yt-dlp can still be updated"
folders
run -v "$work/downloads:/downloads"
! docker logs $name 2>&1 | grep -F "yt-dlp could not be updated" || fail "the update failed"
docker exec -u 1000:1000 $name yt-dlp -U || fail "the web could not update yt-dlp every day"

echo "== stops at once when asked"
start=$SECONDS
docker stop -t 10 $name >/dev/null
[ $((SECONDS - start)) -lt 8 ] || fail "it had to be killed"
echo "ok: exit code $(docker inspect -f '{{.State.ExitCode}}' $name)"
echo "All good."
