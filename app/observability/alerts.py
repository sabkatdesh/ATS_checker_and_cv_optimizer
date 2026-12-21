"""Operational alerts: one log line and exactly one Sentry event, named by the alert.

The Sentry scrubber drops message text, so the tag and fingerprint are what name an event.
"""

from typing import Any, Literal

import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import ignore_logger

LOGGER = "alerts"
# Sentry would turn the error log into a second, unnamed event beside the explicit capture.
ignore_logger(LOGGER)


def capture_alert(
    name: str, *, tag: str = "alert", level: Literal["error", "warning"] = "error"
) -> None:
    """The Sentry event alone, for a caller whose own logger Sentry already ignores."""
    with sentry_sdk.new_scope() as scope:
        scope.set_tag(tag, name)
        scope.fingerprint = [name]
        sentry_sdk.capture_message(name, level=level)


def alert(name: str, **fields: Any) -> None:
    structlog.get_logger(LOGGER).error(name, **fields)
    capture_alert(name)


def alert_warning(name: str, **fields: Any) -> None:
    """Like alert(), at warning level: the app healed it, but somebody should know."""
    structlog.get_logger(LOGGER).warning(name, **fields)
    capture_alert(name, level="warning")
