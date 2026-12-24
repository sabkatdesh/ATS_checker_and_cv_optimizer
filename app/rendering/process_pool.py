"""Killable subprocess pool for PDF rendering.

WeasyPrint can hang or balloon on odd input, and a thread cannot be killed. Renders run in
spawned child processes instead; on a timeout the children are killed and the pool rebuilt.

`render` is synchronous (the worker calls it through asyncio.to_thread). The callable and its
arguments must be picklable (module-level function). The parent never imports WeasyPrint.
Errors never carry the child's message: render errors can quote CV text.

Concurrency: a timeout kills the whole pool, so callers must cap concurrent renders at or
below max_workers (the worker's max_jobs equals max_workers). A healthy render running in the
killed pool (a collateral victim) is re-run once on the fresh pool; if that also fails it
raises RenderFailed (job failed, full refund). A call that itself timed out raises
RenderTimeout and is never retried.
"""

import multiprocessing
import threading
from collections.abc import Callable
from concurrent.futures import CancelledError, ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from typing import Any

import structlog

_log = structlog.get_logger("rendering")


class RenderTimeout(Exception):
    """The render ran past the timeout; its process was killed."""


class RenderFailed(Exception):
    """The render failed. Only the exception type name survives, never its message."""

    def __init__(self, error_type: str) -> None:
        super().__init__(f"render failed: {error_type}")
        self.error_type = error_type


class _ChildError(Exception):
    """Raised in the child in place of the original, so no message text is pickled across."""


def _run(fn: Callable[..., bytes], args: tuple[Any, ...]) -> bytes:
    try:
        return fn(*args)
    except Exception as exc:
        raise _ChildError(type(exc).__name__) from None


class RenderPool:
    def __init__(
        self,
        max_workers: int = 2,
        timeout_s: float = 60,
        max_tasks_per_child: int = 20,
        initializer: Callable[[], None] | None = None,
    ) -> None:
        self._initializer = initializer
        self._max_workers = max_workers
        self._timeout_s = timeout_s
        self._max_tasks = max_tasks_per_child
        self._lock = threading.Lock()
        self._executor: ProcessPoolExecutor | None = None
        self._closed = False
        self._gen = 0

    @classmethod
    def from_settings(
        cls,
        queue: Any,
        max_workers: int = 2,
        initializer: Callable[[], None] | None = None,
    ) -> "RenderPool":
        """Build from QueueSettings (render_timeout_s)."""
        return cls(
            max_workers=max_workers, timeout_s=queue.render_timeout_s, initializer=initializer
        )

    def _get(self) -> tuple[ProcessPoolExecutor, int]:
        with self._lock:
            if self._closed:
                raise RenderFailed("PoolClosed")
            if self._executor is None:
                # spawn: required by max_tasks_per_child, and the only start method on Windows.
                self._executor = ProcessPoolExecutor(
                    max_workers=self._max_workers,
                    mp_context=multiprocessing.get_context("spawn"),
                    max_tasks_per_child=self._max_tasks,
                    initializer=self._initializer,
                )
            return self._executor, self._gen

    def _kill(self, executor: ProcessPoolExecutor) -> None:
        """Kill the children, drop the executor; the next render builds a fresh one."""
        with self._lock:
            if self._executor is executor:
                self._executor = None
                self._gen += 1
        # _processes is private but the only handle to the children (no public kill).
        procs = list(getattr(executor, "_processes", {}).values())
        if not procs:
            _log.warning("render.kill_no_processes")
        for proc in procs:
            try:
                proc.kill()
                proc.join(timeout=2)
            except Exception:  # already gone
                _log.debug("render.kill_skipped")
        executor.shutdown(wait=False, cancel_futures=True)

    def render(self, fn: Callable[..., bytes], *args: Any) -> bytes:
        for attempt in (0, 1):
            executor, gen = self._get()
            try:
                future = executor.submit(_run, fn, args)
                return future.result(timeout=self._timeout_s)
            except FutureTimeout:
                _log.warning("render.timeout", timeout_s=self._timeout_s)
                self._kill(executor)
                raise RenderTimeout(f"render exceeded {self._timeout_s}s") from None
            except _ChildError as exc:
                raise RenderFailed(str(exc)) from None
            except (BrokenProcessPool, CancelledError, RuntimeError) as exc:
                # The pool died under this call: another call's timeout killed it (collateral),
                # or a child crashed. RuntimeError is submit() on an executor just shut down.
                collateral = self._gen != gen
                self._kill(executor)
                if collateral and attempt == 0:
                    continue
                raise RenderFailed(type(exc).__name__) from None
            except RenderFailed:
                raise
            except Exception as exc:  # e.g. an unpicklable argument; never leak its text
                raise RenderFailed(type(exc).__name__) from None
        raise RenderFailed("Unreachable")  # pragma: no cover

    def close(self) -> None:
        with self._lock:
            self._closed = True
            executor, self._executor = self._executor, None
        if executor is not None:
            self._kill(executor)
