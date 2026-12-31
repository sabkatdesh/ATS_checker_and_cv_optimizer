"""restore.sh writes only into an empty scratch database on this machine."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BASH = shutil.which("bash")
if sys.platform == "win32":  # the Windows `bash.exe` on PATH is WSL; use Git's
    git = Path(shutil.which("git") or "git")
    found = [parent / "bin" / "bash.exe" for parent in git.parents]
    BASH = next((str(p) for p in found if p.exists() and "Git" in str(p)), None)

pytestmark = pytest.mark.skipif(not BASH or not Path(BASH).exists(), reason="needs bash")


def restore(url: str) -> subprocess.CompletedProcess[str]:
    command = [str(BASH), "deploy/ops/restore.sh", "missing.age", "missing.key", url]
    return subprocess.run(  # noqa: S603 - fixed script, made-up URLs
        command, capture_output=True, text=True, check=False, timeout=30
    )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:pw-marker@db.example.supabase.co:5432/restore_x",
        "postgresql://u:pw-marker@localhost:5432/postgres",
        "postgresql://u:pw-marker@localhost.example.com:5432/restore_x",
        "postgresql://u:pw-marker@localhost:5432/restore_x?host=db.example.com",
    ],
)
def test_anything_but_a_local_scratch_database_is_refused(url: str) -> None:
    result = restore(url)
    assert result.returncode == 2, result.stderr
    assert "refused" in result.stderr
    assert "pw-marker" not in result.stdout + result.stderr


def test_a_local_scratch_url_passes_the_guard() -> None:
    result = restore("postgresql://u@127.0.0.1:5432/restore_x")
    assert "refused" not in result.stderr  # it goes on to fail on the missing file
    assert result.returncode != 0
