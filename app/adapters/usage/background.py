"""A usage sink that delivers on its own thread, so a slow service never slows a generation."""

import queue
import threading
from collections.abc import Callable

import structlog

from app.observability.alerts import alert_warning
from app.ports.usage import LlmCallRecord

_log = structlog.get_logger("usage")


class BackgroundSink:
    def __init__(
        self, deliver: Callable[[LlmCallRecord], None], *, name: str, maxsize: int = 1000
    ) -> None:
        self._deliver = deliver
        self._name = name
        self._queue: queue.Queue[LlmCallRecord] = queue.Queue(maxsize)
        self._closing = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._dropped = False

    def write(self, record: LlmCallRecord) -> None:
        self._start()
        try:
            self._queue.put_nowait(record)
        except queue.Full:
            if not self._dropped:
                self._dropped = True
                alert_warning("usage.dropped", sink=self._name)

    def close(self, timeout_s: float) -> None:
        """Deliver what is waiting, for at most `timeout_s`."""
        self._closing.set()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def _start(self) -> None:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name=f"usage-{self._name}", daemon=True
                )
                self._thread.start()

    def _run(self) -> None:
        while True:
            try:
                record = self._queue.get(timeout=0.05)
            except queue.Empty:
                if self._closing.is_set():
                    return
                continue
            try:
                self._deliver(record)
            except Exception as exc:  # the type only: a driver's message can hold values
                _log.warning("usage.not_saved", sink=self._name, error_type=type(exc).__name__)
