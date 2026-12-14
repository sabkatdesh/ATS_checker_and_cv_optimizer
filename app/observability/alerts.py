"""Operational alerts: one log line and exactly one Sentry event, named by the alert.

The Sentry scrubber drops message text, so the tag and fingerprint are what name an event.
"""

from typing import Any

import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import ignore_logger

LOGGER = "alerts"
# Sentry would turn the error log into a second, unnamed event beside the explicit capture.
ignore_logger(LOGGER)


def capture_alert(name: str, *, tag: str = "alert") -> None:
    """The Sentry event alone, for a caller whose own logger Sentry already ignores."""
    with sentry_sdk.new_scope() as scope:
        scope.set_tag(tag, name)
        scope.fingerprint = [name]
        sentry_sdk.capture_message(name, level="error")


def alert(name: str, **fields: Any) -> None:
    structlog.get_logger(LOGGER).error(name, **fields)
    capture_alert(name)
