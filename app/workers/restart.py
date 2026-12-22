"""Keeping the worker process alive through a Redis outage.

A Redis error while Arq polls ends its Worker for good, and with it the job pick-up, the reaper
and enforce_cancel. So `main()` runs the Worker in `keep_running`: after a Redis error it waits
(1 s, doubled up to MAX_BACKOFF_S, over again once a run was steady) and starts a new Worker, with
its own event loop, Container and connections. A signal or Ctrl+C ends it, any other error too.

Arq waits for its running tasks before it gives up, so runs in flight finish (they need only
Postgres); what is still open after that is handed over by `graceful_shutdown` as on a shutdown.
"""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import structlog
from arq.worker import Worker

from app.adapters.redis_common import REDIS_DOWN

_log = structlog.get_logger("worker")

FIRST_BACKOFF_S = 1.0
MAX_BACKOFF_S = 30.0
STEADY_AFTER_S = 60.0  # a run this long means Redis was back


def keep_running(
    run_once: Callable[[], None],
    *,
    sleep: Callable[[float], None] | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    """Call `run_once` until it returns (a normal shutdown) or Ctrl+C, again after a Redis
    error. Only the type of the error is logged: its text can carry the host."""
    sleep = sleep or time.sleep
    backoff = FIRST_BACKOFF_S
    try:
        while True:
            started = monotonic()
            try:
                run_once()
                return
            except REDIS_DOWN as exc:
                if monotonic() - started >= STEADY_AFTER_S:
                    backoff = FIRST_BACKOFF_S
                name = type(exc).__name__
                _log.warning("worker.redis_lost", error_type=name, retry_in_s=backoff)
            sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_S)
    except KeyboardInterrupt:
        _log.info("worker.interrupted")


def run_worker(kwargs: dict[str, Any]) -> None:
    """One Arq Worker, from start to shutdown, on an event loop of its own.

    Returns after a signal, even when Redis is down by then. Raises the Redis error that ended
    the Worker. `on_shutdown` (which must stand being called twice) also runs when Arq did not
    get to it: its close() needs Redis first."""
    stopped: list[Any] = []
    with asyncio.Runner() as runner:  # the loop comes from the policy: see use_selector_loop
        asyncio.set_event_loop(runner.get_loop())
        worker = Worker(**kwargs)
        worker.on_stop = stopped.append  # Arq calls it with the signal
        try:
            worker.run()
        except REDIS_DOWN as exc:
            if not stopped:
                raise
            _log.warning("worker.redis_down_at_stop", error_type=type(exc).__name__)
        finally:
            try:
                runner.run(kwargs["on_shutdown"](kwargs["ctx"]))
            except Exception as exc:
                _log.error("worker.shutdown_failed", error_type=type(exc).__name__)
