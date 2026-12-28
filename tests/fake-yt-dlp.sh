#!/bin/sh
# Stands in for yt-dlp in tests/image.sh and tests/jellyfin.sh: makes a short video where the app asks for it.
picture=https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg
for arg in "$@"; do
    case $arg in
        --flat-playlist)
            echo "{\"description\": \"About the channel\", \"thumbnails\": [{\"id\": \"avatar_uncropped\", \"url\": \"$picture\"}]}"
            exit ;;
        home:*) home=${arg#home:} ;;
    esac
done
[ -n "${home:-}" ] || exit 0
mkdir -p "$home"
file="$home/Video [dQw4w9WgXcQ].mp4"
ffmpeg -v error -y -f lavfi -i testsrc=size=320x240:duration=2 "$file" </dev/null
echo 'VFI {"title": "Bread & <butter>", "channel": "A: Channel", "channel_id": "UC1", "upload_date": "20261227", "description": "How to bake"}'
echo "VFF $file"
