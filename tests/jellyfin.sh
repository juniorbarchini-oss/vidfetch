#!/bin/bash
# Checks a built image together with a real Jellyfin: tests/jellyfin.sh IMAGE. Needs Docker, curl and jq.
set -euo pipefail

image=$1
work=$(mktemp -d)
net=vidfetch-net
chmod 755 "$work"
mkdir -m 777 "$work/downloads" "$work/config"

fail() { echo "FAILED: $*"; docker logs vidfetch-check 2>&1 | tail -30; docker logs jellyfin-check 2>&1 | tail -30; exit 1; }
same() { [ "$2" = "$3" ] || fail "$1: expected '$3', got '$2'"; echo "ok: $1 ($2)"; }

client='MediaBrowser Client="check", Device="check", DeviceId="check", Version="1"'
call() { # METHOD PATH [BODY]
    curl -fsS -X "$1" "http://127.0.0.1:8096$2" -H "Authorization: $client${token:+, Token=\"$token\"}" \
        -H 'Content-Type: application/json' ${3:+-d "$3"}
}

docker network create $net >/dev/null
docker run -d --name jellyfin-check --network $net -p 8096:8096 -v "$work/downloads:/media/youtube:ro" jellyfin/jellyfin:latest >/dev/null
token=
for _ in $(seq 60); do call GET /Startup/User >/dev/null 2>&1 && break; sleep 1; done
call POST /Startup/Configuration '{"UICulture":"en-US","MetadataCountryCode":"US","PreferredMetadataLanguage":"en"}'
call GET /Startup/User >/dev/null
call POST /Startup/User '{"Name":"check","Password":"check"}'
call POST /Startup/Complete
login=$(call POST /Users/AuthenticateByName '{"Username":"check","Pw":"check"}')
token=$(jq -r .AccessToken <<< "$login")
user=$(jq -r .User.Id <<< "$login")
call POST '/Auth/Keys?app=vidfetch'
key=$(call GET /Auth/Keys | jq -r '.Items[0].AccessToken')
# As the README says: type Shows, and no internet sources.
none='"MetadataFetchers":[],"ImageFetchers":[]'
call POST '/Library/VirtualFolders?name=YouTube&collectionType=tvshows&paths=%2Fmedia%2Fyoutube&refreshLibrary=false' \
    "{\"LibraryOptions\":{\"TypeOptions\":[{\"Type\":\"Series\",$none},{\"Type\":\"Season\",$none},{\"Type\":\"Episode\",$none}]}}"
echo "Jellyfin $(call GET /System/Info/Public | jq -r .Version) is ready"

docker run -d --name vidfetch-check --network $net -v "$work/config:/config" -v "$work/downloads:/downloads" \
    -v "$PWD/tests/fake-yt-dlp.sh:/opt/yt-dlp/yt-dlp:ro" -e JELLYFIN_URL=http://jellyfin-check:8096 -e JELLYFIN_API_KEY="$key" "$image" >/dev/null
for _ in $(seq 40); do [ "$(docker inspect -f '{{.State.Health.Status}}' vidfetch-check)" = healthy ] && break; sleep 1; done
app() { docker exec vidfetch-check curl -fsS -H 'Content-Type: application/json' -H 'X-VidFetch: 1' "$@"; }
app -d '{"url": "https://youtu.be/dQw4w9WgXcQ"}' http://127.0.0.1:8080/api/add; echo
for _ in $(seq 40); do
    jobs=$(app http://127.0.0.1:8080/api/jobs)
    [ "$(jq -r '.recent[0].library' <<< "$jobs")" = sent ] && break
    sleep 1
done
same "the app told Jellyfin" "$(jq -r '.recent[0].library + .jellyfin_error' <<< "$jobs")" sent

for _ in $(seq 40); do
    found=$(call GET "/Items?userId=$user&recursive=true&includeItemTypes=Episode&fields=Overview")
    [ "$(jq .TotalRecordCount <<< "$found")" != 0 ] && break
    sleep 1
done
sleep 5  # the details arrive shortly after the item
found=$(call GET "/Items?userId=$user&recursive=true&includeItemTypes=Episode&fields=Overview")
(cd "$work/downloads" && find . -type f)
same "episodes" "$(jq .TotalRecordCount <<< "$found")" 1
same "title" "$(jq -r '.Items[0].Name' <<< "$found")" "Bread & <butter>"
same "series" "$(jq -r '.Items[0].SeriesName' <<< "$found")" "A: Channel"
same "season and episode" "$(jq -r '.Items[0] | "\(.ParentIndexNumber) \(.IndexNumber)"' <<< "$found")" "2026 122701"
same "date" "$(jq -r '.Items[0].PremiereDate[:10]' <<< "$found")" 2026-12-27
same "description" "$(jq -r '.Items[0].Overview' <<< "$found")" "How to bake"
same "thumbnail" "$(jq -r '.Items[0].ImageTags | has("Primary")' <<< "$found")" true
series=$(call GET "/Items?userId=$user&recursive=true&includeItemTypes=Series&fields=Overview")
same "poster and description of the channel" \
    "$(jq -r '.Items[0] | "\(.ImageTags | has("Primary")) \(.Overview)"' <<< "$series")" "true About the channel"
echo "All good."
