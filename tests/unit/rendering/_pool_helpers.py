"""Module-level callables for RenderPool tests; spawned children import them by name."""

import os
import time
from pathlib import Path


def make_bytes(payload: bytes) -> bytes:
    return b"%PDF-" + payload


def sleep_forever(pid_file: str) -> bytes:
    Path(pid_file).write_text(str(os.getpid()))
    time.sleep(120)
    return b""


def explode(secret: str) -> bytes:
    raise ValueError(f"cannot render: {secret}")


def pid_of_worker() -> bytes:
    return str(os.getpid()).encode()


def slow_first_time(marker: str) -> bytes:
    """Hangs on the first run (marker absent), returns at once on a later run."""
    m = Path(marker)
    if not m.exists():
        m.write_text("1")
        time.sleep(120)
    return b"%PDF-retried"
