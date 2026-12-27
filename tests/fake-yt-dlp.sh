#!/bin/sh
# Stands in for yt-dlp in tests/image.sh: "downloads" a file where the app asks for it.
for arg in "$@"; do
    case $arg in
        home:*) home=${arg#home:} ;;
        temp:*) mkdir -p "${arg#temp:}" ;;
    esac
done
[ -n "${home:-}" ] || exit 0
file="$home/Video [dQw4w9WgXcQ].mp4"
: > "$file"
echo "VFF $file"
