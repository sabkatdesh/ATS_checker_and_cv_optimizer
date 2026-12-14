"""The real Sentry SDK sending to a list; every piece of global state is restored."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sentry_sdk
import structlog
from pydantic import SecretStr
from sentry_sdk.integrations import logging as sentry_logging
from sentry_sdk.transport import Transport

from app.config.settings import AppSettings

# init_sentry still passes send_default_pii; the SDK only deprecates its spelling.
PII_DEPRECATION = "ignore:The send_default_pii option is deprecated:DeprecationWarning"


class _Collect(Transport):
    def __init__(self, events: list) -> None:
        super().__init__()
        self.events = events

    def capture_envelope(self, envelope: Any) -> None:
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)


@contextmanager
def captured_sentry(monkeypatch) -> Iterator[tuple[AppSettings, list]]:
    """Settings with a DSN, and the events any later sentry_sdk.init sends."""
    events: list = []
    real_init = sentry_sdk.init
    monkeypatch.setattr(
        sentry_sdk, "init", lambda **kw: real_init(transport=_Collect(events), **kw)
    )
    settings = AppSettings(_env_file=None).model_copy(
        update={"sentry_dsn": SecretStr("https://key@sentry.example.invalid/1")}
    )
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    config = structlog.get_config()
    ignored = set(sentry_logging._IGNORED_LOGGERS)
    try:
        yield settings, events
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.get_global_scope().set_client(None)
        sentry_logging._IGNORED_LOGGERS.clear()
        sentry_logging._IGNORED_LOGGERS.update(ignored)
        structlog.configure(**config)
        root.handlers[:] = handlers
        root.setLevel(level)
