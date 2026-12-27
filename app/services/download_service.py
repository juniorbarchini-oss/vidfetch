import os
import re
import signal
import subprocess
import threading
from pathlib import Path

from app.services.ytdlp import COOKIES_FILE, build_base_cmd, link_kind, normalize_url

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOCAL_FALLBACK_DIR = BASE_DIR / "data" / "downloads"

CONFIGURED_DOWNLOAD_DIR = Path(
    os.environ.get("VIDFETCH_DOWNLOAD_DIR", str(LOCAL_FALLBACK_DIR))
).expanduser().resolve()
CONFIGURED_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Evita que una cancelación se cruce con el arranque del proceso.
process_lock = threading.Lock()

job_state = {
    "status": "idle",
    "title": "",
    "progress": 0.0,
    "speed": "-",
    "size": "-",
    "queue": "-",
    "logs": [],
    "running": False,
    "last_output": "",
    "destination": str(CONFIGURED_DOWNLOAD_DIR),
    "mode": "single",
    "process": None,
}


def append_log(message: str):
    if not message:
        return
    job_state["logs"].append(message)
    job_state["logs"] = job_state["logs"][-300:]


def resolve_resolution_value(label: str):
    if not label:
        return "best"
    if label == "best":
        return "best"
    match = re.search(r"(\d+)", str(label))
    if match:
        return match.group(1)
    return "best"


def build_format_string(resolution: str):
    if resolution == "best":
        return 'bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[ext=mp4]/b'
    return f'bv*[height<={resolution}][vcodec^=avc1]+ba[acodec^=mp4a]/b[height<={resolution}][ext=mp4]/b[height<={resolution}]/b'


def parse_progress(line: str):
    if "[download]" not in line:
        return None

    percent_match = re.search(r"(\d+(?:\.\d+)?)%", line)
    size_match = re.search(r"of\s+([^\s]+)", line)
    speed_match = re.search(r"at\s+([^\s]+)", line)

    if not percent_match:
        return None

    data = {"percent": float(percent_match.group(1))}
    if size_match:
        data["size"] = size_match.group(1)
    if speed_match:
        data["speed"] = speed_match.group(1)
    return data


def parse_playlist_position(line: str):
    patterns = [
        r"Downloading item\s+(\d+)\s+of\s+(\d+)",
        r"Downloading video\s+(\d+)\s+of\s+(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, line, flags=re.IGNORECASE)
        if match:
            return {"current": match.group(1), "total": match.group(2)}
    return None


def start_download(url: str, resolution_label: str, mode: str = "single"):
    if job_state["running"]:
        raise RuntimeError("Ya hay una descarga en progreso")

    url = normalize_url(url)
    resolution_value = resolve_resolution_value(resolution_label)
    mode = "playlist" if mode == "playlist" else "single"
    if mode == "single" and link_kind(url) == "collection":
        raise ValueError(
            "Este enlace es una playlist o un canal. "
            "Para descargar todos sus videos, elige el modo «Playlist completa»."
        )

    job_state["status"] = "starting"
    job_state["title"] = ""
    job_state["progress"] = 0.0
    job_state["speed"] = "-"
    job_state["size"] = "-"
    job_state["queue"] = "-"
    job_state["logs"] = []
    job_state["running"] = True
    job_state["destination"] = str(CONFIGURED_DOWNLOAD_DIR)
    job_state["mode"] = mode

    append_log(f"Iniciando descarga: {url}")
    append_log(f"Resolución elegida: {resolution_label}")
    append_log(f"Modo: {mode}")
    append_log(f"Destino fijo del servidor: {CONFIGURED_DOWNLOAD_DIR}")
    if COOKIES_FILE.exists():
        append_log(f"Usando cookies: {COOKIES_FILE}")
    else:
        append_log("Sin archivo de cookies; YouTube puede bloquear la extracción.")

    thread = threading.Thread(
        target=_download_worker,
        args=(url, resolution_value, mode),
        daemon=True,
    )
    thread.start()


def _download_worker(url: str, resolution_value: str, mode: str):
    try:
        fmt = build_format_string(resolution_value)
        output_template = str(CONFIGURED_DOWNLOAD_DIR / "%(title).150B [%(id)s].%(ext)s")

        cmd = build_base_cmd()

        cmd.append("--yes-playlist" if mode == "playlist" else "--no-playlist")

        cmd.extend([
            "--newline",
            "--progress",
            "--merge-output-format", "mp4",
            "-f", fmt,
            "-o", output_template,
            "--", url,
        ])

        append_log("Comando:")
        append_log(" ".join(f'"{c}"' if " " in c else c for c in cmd))

        with process_lock:
            if job_state["status"] == "cancelled":
                append_log("Descarga cancelada por el usuario.")
                return
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,  # permite detener también a ffmpeg
            )
            job_state["process"] = process
            job_state["status"] = "downloading"

        errors = []
        for line in process.stdout:
            line = line.strip()
            if not line:
                continue

            job_state["last_output"] = line
            append_log(line)
            if line.startswith("ERROR:"):
                errors.append(line)

            if "[download] Destination:" in line:
                destination = line.split("Destination:", 1)[-1].strip()
                job_state["title"] = os.path.basename(destination)

            progress = parse_progress(line)
            if progress:
                job_state["progress"] = progress.get("percent", job_state["progress"])
                job_state["speed"] = progress.get("speed", job_state["speed"])
                job_state["size"] = progress.get("size", job_state["size"])

            queue_info = parse_playlist_position(line)
            if queue_info:
                job_state["queue"] = f'{queue_info["current"]} de {queue_info["total"]}'

        code = process.wait()
        job_state["process"] = None

        if job_state["status"] == "cancelled":
            append_log("Descarga cancelada por el usuario.")
        elif code == 0:
            job_state["status"] = "completed"
            job_state["progress"] = 100.0
            append_log(f"Descarga completada en: {CONFIGURED_DOWNLOAD_DIR}")
        else:
            job_state["status"] = "error"
            append_log(f"ERROR: la descarga terminó con código {code}")
            if mode == "playlist":
                # Se repiten al final: el progreso de los demás videos ya los borró del registro.
                append_log("No se pudo descargar todo. Errores:")
                for error in errors[-50:]:
                    append_log(error)

    except Exception as exc:
        job_state["status"] = "error"
        job_state["process"] = None
        append_log(f"ERROR: {exc}")
    finally:
        job_state["running"] = False


def cancel_download():
    """Pide parar; "running" sigue activo hasta que el proceso termina de verdad."""
    with process_lock:
        if not job_state["running"] or job_state["status"] == "cancelled":
            return False
        process = job_state["process"]
        if process and process.poll() is not None:
            return False
        job_state["status"] = "cancelled"
        append_log("Cancelando descarga...")
        if process:
            os.killpg(process.pid, signal.SIGTERM)
        return True


def get_status():
    return {
        "status": job_state["status"],
        "title": job_state["title"],
        "progress": job_state["progress"],
        "speed": job_state["speed"],
        "size": job_state["size"],
        "queue": job_state["queue"],
        "logs": job_state["logs"],
        "running": job_state["running"],
        "destination": job_state["destination"],
        "mode": job_state["mode"],
    }
