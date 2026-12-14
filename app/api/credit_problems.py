"""Credit errors raised inside a request, as problem responses (never server text)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import sentry_sdk
import structlog

from app.api.errors import AppError
from app.domain.credits.errors import (
    CreditsRejected,
    DailyLimitReached,
    InsufficientCredits,
    UnknownTemplate,
    UnknownTier,
)

_log = structlog.get_logger("credits")


def _ledger_error() -> AppError:
    return AppError("CREDITS_ERROR", 500, "Credits error", "Your credits could not be updated.")


@contextmanager
def credit_problems(available: Callable[[], int]) -> Iterator[None]:
    """`available` is read only for a 402, after the refused transaction has rolled back."""
    try:
        yield
    except InsufficientCredits as exc:
        raise AppError(
            "INSUFFICIENT_CREDITS",
            402,
            "Not enough credits",
            "You do not have enough credits for this.",
            credits_required=exc.required,
            credits_available=available(),
        ) from None
    except DailyLimitReached as exc:
        raise AppError(
            "DAILY_LIMIT_REACHED",
            429,
            "Daily limit reached",
            f"Free accounts can start {exc.limit} generations a day.",
            retry_after=exc.retry_after_s,
        ) from None
    except UnknownTemplate:
        raise AppError(
            "TEMPLATE_UNKNOWN", 422, "Unknown template", "This template is not available."
        ) from None
    except UnknownTier:
        _log.error("credits.unknown_tier")
        raise _ledger_error() from None
    except CreditsRejected as exc:
        _log.error("credits.rejected", code=exc.code)
        if exc.code != "IDEMPOTENCY_MISMATCH":
            raise _ledger_error() from None
        # Ledger keys are derived by the server, so a mismatch is a bug.
        sentry_sdk.capture_message("credits.idempotency_mismatch", level="error")
        raise AppError("CREDITS_CONFLICT", 409, "Credits conflict", "Please try again.") from None
