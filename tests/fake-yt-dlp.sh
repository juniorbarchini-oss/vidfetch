#!/bin/sh
# Stands in for yt-dlp in tests/image.sh: "downloads" a file where the app asks for it.
while [ $# -gt 0 ]; do
    [ "$1" = -o ] && : > "$(dirname "$2")/Video [dQw4w9WgXcQ].mp4"
    shift
done
