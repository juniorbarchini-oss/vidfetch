import os

import pytest


@pytest.fixture
def fake_ytdlp(tmp_path, monkeypatch):
    """Pone en PATH un yt-dlp de shell; devuelve el archivo con los argumentos recibidos."""
    def install(script: str):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        args_file = tmp_path / "args.txt"
        exe = bin_dir / "yt-dlp"
        exe.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{args_file}'\n{script}\n")
        exe.chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        return args_file
    return install
