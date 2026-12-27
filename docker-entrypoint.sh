#!/bin/sh
# YouTube cambia a menudo: se intenta actualizar yt-dlp, pero la web arranca aunque falle.
timeout 60 yt-dlp -U || echo "AVISO: no se pudo actualizar yt-dlp; se sigue con la versión instalada."
exec uvicorn app.main:app --host 0.0.0.0 --port 8080
