import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "docker-entrypoint.sh"


def test_arranca_sin_actualizar(fake_ytdlp, tmp_path):
    fake_ytdlp("exit 100")
    uvicorn = tmp_path / "bin" / "uvicorn"
    uvicorn.write_text('#!/bin/sh\necho "uvicorn $*"\n')
    uvicorn.chmod(0o755)
    result = subprocess.run(["sh", str(SCRIPT)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "uvicorn app.main:app --host 0.0.0.0 --port 8080" in result.stdout
    assert "versión instalada" in result.stdout
