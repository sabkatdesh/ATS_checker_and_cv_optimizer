import ctypes
import os
import sys
import threading
import time
import traceback
from pathlib import Path

import pytest

from app.rendering.process_pool import RenderFailed, RenderPool, RenderTimeout
from tests.unit.rendering import _pool_helpers as h

CANARY = "CANARY-Jane Doe, 12 Secret Rd, jane@example.com"


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@pytest.fixture
def pool():
    p = RenderPool(max_workers=1, timeout_s=3)
    yield p
    p.close()


def test_render_returns_bytes(pool):
    p = RenderPool(max_workers=1, timeout_s=30)
    try:
        assert p.render(h.make_bytes, b"x") == b"%PDF-x"
    finally:
        p.close()


def test_render_timeout_kills_and_recovers(pool, tmp_path: Path):
    pid_file = tmp_path / "pid"
    with pytest.raises(RenderTimeout):
        pool.render(h.sleep_forever, str(pid_file))
    deadline = time.monotonic() + 10
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    stuck = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while _alive(stuck) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(stuck)
    pool._timeout_s = 30
    new_pid = int(pool.render(h.pid_of_worker))
    assert new_pid != stuck


def test_render_exception_propagates_type_not_text(pool):
    pool._timeout_s = 30
    with pytest.raises(RenderFailed) as info:
        pool.render(h.explode, CANARY)
    err = info.value
    assert err.error_type == "ValueError"
    assert CANARY not in str(err) and CANARY not in repr(err)
    assert err.__cause__ is None
    assert CANARY not in "".join(traceback.format_exception(err))
    assert "Jane" not in "".join(map(str, err.args))


def test_unpicklable_argument_is_render_failed_with_type_only(pool):
    pool._timeout_s = 30
    with pytest.raises(RenderFailed) as info:
        pool.render(h.make_bytes, lambda: CANARY)
    assert CANARY not in "".join(traceback.format_exception(info.value))
    assert info.value.error_type  # a type name only


def test_render_after_close_is_render_failed():
    p = RenderPool(max_workers=1)
    p.close()
    with pytest.raises(RenderFailed) as info:
        p.render(h.make_bytes, b"x")
    assert info.value.error_type == "PoolClosed"


def test_collateral_victim_is_retried_once_on_the_fresh_pool(tmp_path: Path):
    p = RenderPool(max_workers=2, timeout_s=4)
    out: dict[str, object] = {}

    def run(name: str, fn, *args) -> None:
        try:
            out[name] = p.render(fn, *args)
        except Exception as exc:
            out[name] = exc

    try:
        a = threading.Thread(target=run, args=("a", h.sleep_forever, str(tmp_path / "pid")))
        a.start()
        time.sleep(1)
        b = threading.Thread(target=run, args=("b", h.slow_first_time, str(tmp_path / "m")))
        b.start()
        a.join(30)
        b.join(30)
    finally:
        p.close()
    assert isinstance(out["a"], RenderTimeout)
    assert out["b"] == b"%PDF-retried"


def test_container_renders_in_process_without_pool_and_pooled_with_one():
    from app.config.settings import AppSettings
    from app.container import Container
    from app.container_jobs import JobPorts
    from app.rendering.pooled import PooledCoverLetterRenderer, PooledPdfRenderer

    class Fake:
        def render(self, **_: object) -> bytes:
            return b"direct"

    plain = Container(AppSettings(), pdf_factory=Fake)  # type: ignore[arg-type]
    assert isinstance(plain.make_pdf_renderer(), Fake)
    pool = RenderPool(max_workers=1)
    try:
        pooled = Container(AppSettings(), pdf_factory=Fake, job_ports=JobPorts(render_pool=pool))  # type: ignore[arg-type]
        assert isinstance(pooled.make_pdf_renderer(), PooledPdfRenderer)
        assert isinstance(pooled.make_cover_letter_renderer(), PooledCoverLetterRenderer)
        letter = pooled.make_cover_letter_renderer()
        assert letter.to_plain_text({"salutation": "Hi", "sign_off": "Bye"}, "Ann").endswith("Ann")
    finally:
        pool.close()
