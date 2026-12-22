"""The worker process outlives a Redis outage: Arq's loop ends on it, so a new one is started."""

import asyncio
import signal
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError
from structlog.testing import capture_logs

from app.config.queue_settings import RedisSettings
from app.config.settings import AppSettings
from app.workers import restart
from app.workers import worker as worker_mod
from app.workers.restart import MAX_BACKOFF_S, STEADY_AFTER_S, keep_running, run_worker

SECRET = "redis://user:hunter2@cache.internal:6380"  # noqa: S105 - must not be logged


class Runs:
    """A worker runner that fails `failures` times, each after `lived` seconds, then stops."""

    def __init__(self, failures: int, error: BaseException | None = None, lived: float = 0) -> None:
        self.failures, self.lived = failures, lived
        self.error = error or RedisConnectionError(SECRET)
        self.starts, self.now = 0, 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> None:
        self.starts += 1
        self.now += self.lived
        if self.starts <= self.failures:
            raise self.error

    def keep(self) -> None:
        keep_running(self, sleep=self.sleeps.append, monotonic=lambda: self.now)


def test_the_worker_is_started_again_after_redis_errors():
    runs = Runs(failures=3)
    with capture_logs() as logs:
        runs.keep()  # returns after the run that ends by itself (a normal shutdown)
    assert (runs.starts, runs.sleeps) == (4, [1, 2, 4])
    lost = [e for e in logs if e["event"] == "worker.redis_lost"]
    assert [(e["error_type"], e["retry_in_s"]) for e in lost] == [
        ("ConnectionError", 1),
        ("ConnectionError", 2),
        ("ConnectionError", 4),
    ]
    assert "hunter2" not in repr(logs) and "cache.internal" not in repr(logs)


def test_the_backoff_is_capped():
    runs = Runs(failures=10)
    runs.keep()
    assert runs.sleeps[-1] == MAX_BACKOFF_S == max(runs.sleeps)


def test_a_worker_that_ran_for_a_while_starts_the_backoff_over():
    runs = Runs(failures=3, lived=STEADY_AFTER_S)
    runs.keep()
    assert runs.sleeps == [1, 1, 1]


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionResetError()])
def test_builtin_connection_errors_count_as_redis_down(error):
    runs = Runs(failures=1, error=error)
    runs.keep()
    assert runs.starts == 2


def test_other_errors_end_the_process():
    runs = Runs(failures=1, error=ValueError("a bug"))
    with pytest.raises(ValueError):
        runs.keep()
    assert (runs.starts, runs.sleeps) == (1, [])


def test_ctrl_c_stops_it():
    runs = Runs(failures=1, error=KeyboardInterrupt())
    runs.keep()
    assert (runs.starts, runs.sleeps) == (1, [])


def test_ctrl_c_during_the_backoff_stops_it():
    runs = Runs(failures=5)

    def interrupted(_: float) -> None:
        raise KeyboardInterrupt

    keep_running(runs, sleep=interrupted, monotonic=lambda: 0.0)
    assert runs.starts == 1


# -- one run ----------------------------------------------------------------------------------


class FakeWorker:
    """Arq's Worker as far as run_worker sees it."""

    stop_with: signal.Signals | None = None
    error: BaseException | None = None
    loops: list = []

    def __init__(self, **kwargs) -> None:
        self.on_stop = None
        self.kwargs = kwargs
        self.loop = asyncio.get_event_loop()
        self.loops.append(self.loop)

    def run(self) -> None:
        self.loop.run_until_complete(self.kwargs["on_startup"](self.kwargs["ctx"]))
        if self.stop_with is not None:
            self.on_stop(self.stop_with)
        if self.error is not None:
            raise self.error  # as when Arq's own close() finds Redis down: no on_shutdown


@pytest.fixture
def fake_arq(monkeypatch):
    monkeypatch.setattr(restart, "Worker", FakeWorker)
    monkeypatch.setattr(FakeWorker, "loops", [])
    return FakeWorker


def _kwargs() -> tuple[dict, list[str]]:
    seen: list[str] = []

    async def up(ctx) -> None:
        seen.append("up")
        ctx["loop"] = asyncio.get_running_loop()

    async def down(ctx) -> None:
        assert asyncio.get_running_loop() is ctx["loop"]  # its clients belong to that loop
        seen.append("down")

    return {"ctx": {}, "on_startup": up, "on_shutdown": down}, seen


def test_a_failed_run_still_shuts_down_on_its_own_loop(fake_arq, monkeypatch):
    monkeypatch.setattr(fake_arq, "error", RedisConnectionError(SECRET))
    for _ in range(2):
        kwargs, seen = _kwargs()
        with pytest.raises(RedisConnectionError):
            run_worker(kwargs)
        assert seen == ["up", "down"]
    first, second = fake_arq.loops
    assert first is not second and first.is_closed() and second.is_closed()


def test_a_signal_is_a_stop_even_when_redis_is_down(fake_arq, monkeypatch):
    monkeypatch.setattr(fake_arq, "stop_with", signal.SIGTERM)
    monkeypatch.setattr(fake_arq, "error", RedisConnectionError(SECRET))
    kwargs, seen = _kwargs()
    run_worker(kwargs)  # returns, so keep_running stops
    assert seen == ["up", "down"]


def test_a_failing_shutdown_does_not_hide_the_redis_error(fake_arq, monkeypatch):
    monkeypatch.setattr(fake_arq, "error", RedisConnectionError(SECRET))
    kwargs, _ = _kwargs()

    async def broken(ctx) -> None:
        raise RuntimeError(SECRET)

    kwargs["on_shutdown"] = broken
    with capture_logs() as logs, pytest.raises(RedisConnectionError):
        run_worker(kwargs)
    [failed] = [e for e in logs if e["event"] == "worker.shutdown_failed"]
    assert failed["error_type"] == "RuntimeError" and "hunter2" not in repr(logs)


def test_a_real_arq_worker_without_redis_is_retried(monkeypatch):
    """The whole of main(), with nothing listening on the port."""
    url = SecretStr("redis://127.0.0.1:1/15")
    settings = AppSettings(
        _env_file=None, env="test", redis=RedisSettings(url=url, socket_timeout_s=0.2)
    )
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(worker_mod, "use_selector_loop", lambda: None)
    monkeypatch.setattr(worker_mod, "load_settings", lambda: settings)
    monkeypatch.setattr(worker_mod, "configure_logging", lambda obs: None)
    monkeypatch.setattr(worker_mod, "init_sentry", lambda settings: None)
    # Only the module's own name: a patched time.sleep would reach other threads too.
    monkeypatch.setattr(restart, "time", SimpleNamespace(sleep=sleep))
    worker_mod.main()
    assert sleeps == [1, 2]
