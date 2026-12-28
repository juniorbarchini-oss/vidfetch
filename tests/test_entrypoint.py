import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "docker-entrypoint.sh"


@pytest.fixture
def start(fake_ytdlp, tmp_path):
    """Runs the entrypoint with the user it is told, whoever runs the tests."""
    def run(uid=0, ytdlp="exit 0", **env):
        fake_ytdlp(ytdlp)
        fakes = {
            "id": f"echo {uid}",
            "uvicorn": 'echo "uvicorn $*"',
            # Notes the user and runs the command without changing it.
            "setpriv": 'echo "setpriv $1 $2 $3 $4 $5" >> "$CALLS"; shift 5; exec "$@"',
        }
        for name, script in fakes.items():
            exe = tmp_path / "bin" / name
            exe.write_text(f"#!/bin/sh\n{script}\n")
            exe.chmod(0o755)
        calls = tmp_path / "calls"
        calls.write_text("")
        env = {
            **os.environ, "CALLS": str(calls), "VIDFETCH_DOWNLOAD_DIR": str(tmp_path / "videos"),
            "YTDLP_COOKIES_FILE": str(tmp_path / "cookies.txt"), "VIDFETCH_CONFIG_DIR": str(tmp_path / "config"), **env,
        }
        result = subprocess.run(["sh", str(SCRIPT)], capture_output=True, text=True, timeout=10, env=env)
        result.calls = calls.read_text().splitlines()
        return result
    return run


def test_starts_when_the_update_fails(start):
    result = start(ytdlp="exit 100")
    assert result.returncode == 0, result.stderr
    assert "uvicorn app.main:app --host 0.0.0.0 --port 8080" in result.stdout
    assert "WARNING: yt-dlp could not be updated" in result.stdout


def test_root_becomes_1000_by_default(start):
    result = start()
    assert result.calls[-1] == "setpriv --reuid 1000 --regid 1000 --clear-groups"
    assert "uvicorn app.main:app" in result.stdout


def test_root_becomes_the_chosen_user(start):
    assert start(PUID="1234", PGID="2345").calls[-1] == "setpriv --reuid 1234 --regid 2345 --clear-groups"


def test_without_root_the_user_is_not_changed(start):
    result = start(uid=1500, PUID="1234")
    assert result.returncode == 0 and result.calls == []
    assert "uvicorn app.main:app" in result.stdout


@pytest.mark.parametrize("env", [{"PUID": "me"}, {"PGID": "-1"}, {"PUID": "10 00"}])
def test_an_invalid_user_is_explained(start, env):
    result = start(**env)
    assert result.returncode == 1 and "must be numbers" in result.stdout
    assert "uvicorn" not in result.stdout


@pytest.mark.skipif(os.getuid() == 0, reason="root can write everywhere")
def test_warns_about_channels_of_another_user(start, tmp_path):
    for name in ("Fine", "Not mine", "Other things"):
        (tmp_path / "videos" / name / "Season 2026").mkdir(parents=True)
    for name in ("Fine", "Not mine"):
        (tmp_path / "videos" / name / "tvshow.nfo").touch()
    for name in ("Not mine", "Other things"):
        (tmp_path / "videos" / name / "Season 2026").chmod(0o555)
    result = start(uid=os.getuid())
    assert "cannot write to 1 channel folders" in result.stdout and "Not mine/Season 2026" in result.stdout
    assert "Other things" not in result.stdout and "uvicorn app.main:app" in result.stdout
