FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV VIDFETCH_DOWNLOAD_DIR=/downloads
ENV YTDLP_COOKIES_FILE=/config/youtube_cookies.txt
# The user the web runs as. The container starts as root only to prepare it.
ENV PUID=1000
ENV PGID=1000

WORKDIR /app

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    unzip \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Official yt-dlp binary
RUN curl -fL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp \
    -o /usr/local/bin/yt-dlp \
    && chmod 755 /usr/local/bin/yt-dlp

# Deno, the JavaScript runtime that yt-dlp recommends for YouTube. It goes to /usr/local/bin, where any user can run it.
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh \
    && chmod 755 /usr/local/bin/deno

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App
COPY app ./app
COPY docker-entrypoint.sh .

# A home that any user can write to, because the user is not known until the container starts.
RUN mkdir -p /downloads /config /home/vidfetch/.cache \
    && chmod 1777 /home/vidfetch /home/vidfetch/.cache
ENV HOME=/home/vidfetch
ENV XDG_CACHE_HOME=/home/vidfetch/.cache
ENV DENO_DIR=/home/vidfetch/.cache/deno

EXPOSE 8080

# Time to start: updating yt-dlp can take up to 60 s before the web is up.
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --start-interval=2s \
    CMD curl -fsS http://127.0.0.1:8080/api/health || exit 1

CMD ["sh", "/app/docker-entrypoint.sh"]
