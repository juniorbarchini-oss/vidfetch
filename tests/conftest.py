import os
import time

import pytest


@pytest.fixture
def fake_ytdlp(tmp_path, monkeypatch):
    """Puts a shell yt-dlp in PATH; returns the file with the arguments of the last call."""
    def install(script: str):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        args_file = tmp_path / "args.txt"
        exe = bin_dir / "yt-dlp"
        exe.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{args_file}'\n{script}\n")
        exe.chmod(0o755)
        if str(bin_dir) not in os.environ["PATH"]:
            monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        return args_file
    return install


@pytest.fixture
def wait_until():
    def wait(condition, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.01)
    return wait
