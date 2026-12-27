# VidFetch

Descarga videos y playlists de YouTube a tu propio servidor desde una web sencilla, en español.
Pegas un enlace, eliges la resolución y el archivo queda en la carpeta que indiques, listo para Jellyfin, Plex o cualquier
reproductor.

![Pantalla de VidFetch](docs/pantalla.png)

## Qué hace

- Detecta si el enlace es un video o una playlist.
- Descarga en MP4 (H.264/AAC) hasta 1080p, un formato compatible con casi todos los equipos.
- Muestra el progreso y permite cancelar.
- Mantiene `yt-dlp` al día cada vez que arranca.

Solo admite enlaces de YouTube.

> [!WARNING]
> VidFetch no tiene contraseña. Úsalo en tu red local o a través de una VPN, y no lo expongas a internet.

## Instalar

Necesitas Docker con Docker Compose.

1. Descarga [`docker-compose.yml`](docker-compose.yml) en una carpeta del servidor. Si usas ZimaOS o CasaOS, usa
   [`docker-compose.zimaos.yml`](docker-compose.zimaos.yml) y guárdalo como `docker-compose.yml`.
2. Cambia, si quieres, la carpeta de descargas: es la parte izquierda de la línea que termina en `:/downloads`.
3. Arranca:
   ```bash
   docker compose up -d
   ```
4. Abre `http://IP-DEL-SERVIDOR:8080`.

## Actualizar

VidFetch pregunta a GitHub cada 12 horas si hay una versión nueva, y también con el botón «Buscar actualizaciones».
No envía datos de tu instalación. La página avisa, pero no se reemplaza a sí misma:

- **Con [Nucleus](https://github.com/juniorbarchini-oss/nucleus):** detecta la versión nueva y la instala con un botón. Si no
  arranca bien, vuelve a la anterior. Espera a que no haya descargas en curso, porque se interrumpen.
- **A mano:** escribe la versión nueva en `docker-compose.yml` y ejecuta:
  ```bash
  docker compose pull && docker compose up -d
  ```

## Uso

- Un video abierto desde una playlist descarga solo ese video. Para bajarla entera, elige el modo «Playlist completa».
- Los archivos se guardan como `Título [ID].mp4`.
- El botón «Pegar» solo aparece con HTTPS o en `localhost`, por una restricción de los navegadores.

## Configuración

| Variable | Uso | Por defecto |
|---|---|---|
| `VIDFETCH_DOWNLOAD_DIR` | Carpeta de descargas dentro del contenedor | `/downloads` |
| `YTDLP_COOKIES_FILE` | Cookies de YouTube, opcionales | `/config/youtube_cookies.txt` |
| `UPDATE_CHECK` | `false` desactiva la revisión cada 12 horas | `true` |

El archivo de cookies da acceso a tu cuenta: no lo compartas ni lo subas a ningún repositorio.

## Si YouTube bloquea las descargas (error 403)

1. Reinicia el contenedor para actualizar `yt-dlp`:
   ```bash
   docker compose restart
   ```
2. Si sigue igual, crea `yt-dlp.conf` en la carpeta que tienes montada en `/config`, con este contenido:
   ```text
   --extractor-args "youtube:player-client=mweb,web_embedded,tv"
   ```
3. Añade esta línea a `volumes`, con la ruta de esa carpeta, y conserva las demás:
   ```yaml
   - ./config/yt-dlp.conf:/etc/yt-dlp.conf:ro
   ```
4. Aplica el cambio:
   ```bash
   docker compose up -d
   ```

## Próximos pasos

- Cola de descargas que se conserva al reiniciar, y contraseña opcional.
- Carpetas, datos y miniaturas para Jellyfin.
- Seguir canales y recibir avisos de videos nuevos.

## Desarrollo

Con Python 3.12:

```bash
pip install -r requirements-dev.txt && pytest
```

Para compilar la imagen desde el código:

```bash
docker build -t vidfetch .
```

## Aviso legal

Descarga solo contenido propio o que tengas permiso para guardar, y respeta los derechos de autor y las condiciones de
YouTube. Este proyecto no está afiliado a YouTube ni a Google.

## Licencia

[MIT](LICENSE). La imagen de Docker incluye programas de terceros con sus propias licencias, entre ellos
[yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org) y [Deno](https://deno.com).
