FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV VIDFETCH_DOWNLOAD_DIR=/downloads
ENV YTDLP_COOKIES_FILE=/config/youtube_cookies.txt

WORKDIR /app

# Dependencias del sistema
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    unzip \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# yt-dlp binario oficial
RUN curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp \
    -o /usr/local/bin/yt-dlp \
    && chmod a+rx /usr/local/bin/yt-dlp

# Deno (runtime JS recomendado por yt-dlp para YouTube)
RUN curl -fsSL https://deno.land/install.sh | sh \
    && ln -s /root/.deno/bin/deno /usr/local/bin/deno

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App
COPY app ./app
COPY docker-entrypoint.sh .

# Carpetas internas
RUN mkdir -p /downloads /config

EXPOSE 8080

CMD ["sh", "/app/docker-entrypoint.sh"]
