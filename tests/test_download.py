import time

import pytest

from app.services import download_service as ds

ID = "dQw4w9WgXcQ"
VIDEO = f"https://www.youtube.com/watch?v={ID}"
PLAYLIST = "https://www.youtube.com/playlist?list=PL1"


def wait_until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, f"tiempo agotado: {ds.get_status()}"
        time.sleep(0.02)


def finished():
    return not ds.job_state["running"]


@pytest.fixture(autouse=True)
def clean_job(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "CONFIGURED_DOWNLOAD_DIR", tmp_path)
    ds.job_state.update(status="idle", running=False, process=None, logs=[])
    yield
    ds.cancel_download()
    wait_until(finished)


def test_comando(fake_ytdlp, tmp_path):
    args = fake_ytdlp("exit 0")
    ds.start_download(VIDEO, "720")
    wait_until(finished)
    sent = args.read_text().splitlines()
    assert sent[-2:] == ["--", VIDEO]
    assert sent[sent.index("-o") + 1] == f"{tmp_path}/%(title).150B [%(id)s].%(ext)s"
    assert "--no-playlist" in sent
    assert ds.get_status()["status"] == "completed"


def test_formato():
    assert ds.build_format_string("720") == (
        "bv*[height<=720][vcodec^=avc1]+ba[acodec^=mp4a]"
        "/b[height<=720][ext=mp4]/b[height<=720]/b"
    )


def test_playlist_en_modo_unico(fake_ytdlp):
    args = fake_ytdlp("exit 0")
    with pytest.raises(ValueError, match="Playlist completa"):
        ds.start_download(PLAYLIST, "best", "single")
    assert finished() and not args.exists()


def test_cancelar(fake_ytdlp):
    # Tarda un poco en cerrarse tras pedirle que pare, como al limpiar archivos.
    fake_ytdlp("trap 'sleep 0.4; exit 143' TERM\necho listo\nwhile :; do sleep 0.05; done")
    ds.start_download(VIDEO, "best")
    wait_until(lambda: "listo" in ds.job_state["logs"])
    assert ds.cancel_download() is True
    assert ds.get_status()["running"] is True
    with pytest.raises(RuntimeError):
        ds.start_download(VIDEO, "best")
    wait_until(finished)
    assert ds.get_status()["status"] == "cancelled"


def test_cancelar_detiene_tambien_ffmpeg(fake_ytdlp):
    # El hijo conserva la salida abierta: si sobrevive, la descarga no termina.
    fake_ytdlp("sleep 30 &\necho listo\nwait")
    ds.start_download(VIDEO, "best")
    wait_until(lambda: "listo" in ds.job_state["logs"])
    ds.cancel_download()
    wait_until(finished)


def test_playlist_parcial(fake_ytdlp):
    # Tras el fallo llegan más líneas de las que el registro conserva.
    fake_ytdlp(
        "echo 'ERROR: [youtube] abc: Private video'\n"
        "i=0; while [ $i -lt 400 ]; do echo \"[download] $i\"; i=$((i+1)); done\n"
        "exit 1"
    )
    ds.start_download(PLAYLIST, "best", "playlist")
    wait_until(finished)
    status = ds.get_status()
    log = "\n".join(status["logs"])
    assert status["status"] == "error"
    assert "No se pudo descargar todo" in log
    assert "ERROR: [youtube] abc: Private video" in log
