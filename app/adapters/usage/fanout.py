"""One record, several sinks: a failing one does not affect the others."""

from collections.abc import Sequence

import structlog

from app.ports.usage import LlmCallRecord, UsageSink

_log = structlog.get_logger("usage")


class FanoutSink:
    def __init__(self, sinks: Sequence[UsageSink]) -> None:
        self._sinks = list(sinks)

    def write(self, record: LlmCallRecord) -> None:
        for sink in self._sinks:
            try:
                sink.write(record)
            except Exception as exc:
                _log.warning("usage.sink_failed", error_type=type(exc).__name__)

    def close(self, timeout_s: float) -> None:
        for sink in self._sinks:
            try:
                sink.close(timeout_s)
            except Exception as exc:
                _log.warning("usage.sink_failed", error_type=type(exc).__name__)
