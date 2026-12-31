"""structlog + stdlib logging configured so every line is JSON and redacted."""

import logging
import re
import sys
from typing import TextIO

import structlog
from structlog.typing import Processor

from app.config.settings import ObsSettings
from app.observability.redaction import redact_processor, safe_exc_processor

_MARK = "_cv_obs_handler"
# Set up by uvicorn before it imports the app: its own handlers print whole tracebacks.
_UVICORN = ("uvicorn", "uvicorn.access")
# Libraries that write exception text into the message itself, where no processor can tell it.
_WITH_EXCEPTION_TEXT = ("arq.worker", "arq.connections", "asyncio")
# What arq.connections may name: a host, a port or a class, never a sentence.
_NAME = re.compile(r"[\w.:-]{1,100}")
# HTTP clients log whole request URLs at INFO, and storage paths hold user ids.
_URL_LOGGERS = ("httpx", "httpcore")


class _NoExceptionText(logging.Filter):
    """On the logger, not the handler, so Sentry's breadcrumbs get the cleaned record too."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):  # Arq: "... failed, %s: %s"
            record.args = tuple(
                type(a).__name__ if isinstance(a, BaseException) else a for a in record.args
            )
            if record.name == "arq.connections":  # its errors may come already stringified
                record.args = tuple(
                    "[text]" if isinstance(a, str) and not _NAME.fullmatch(a) else a
                    for a in record.args
                )
        if record.name == "asyncio" and isinstance(record.msg, str):
            # A constant summary, then lines with the repr of the task and its exception.
            record.msg = record.msg.partition("\n")[0]
        return True


_no_exception_text = _NoExceptionText()


def configure_logging(obs: ObsSettings, *, stream: TextIO | None = None) -> None:
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        safe_exc_processor,
        redact_processor,
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    renderer = (
        structlog.processors.JSONRenderer()
        if obs.log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
        )
    )
    setattr(handler, _MARK, True)
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, _MARK, False)]:
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(obs.log_level)
    for name in _URL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in _UVICORN:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    for name in _WITH_EXCEPTION_TEXT:
        logging.getLogger(name).addFilter(_no_exception_text)  # a no-op the second time
