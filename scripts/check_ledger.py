"""Nightly check that balances, the credit ledger and reservations agree (M5, E8).

    uv run python scripts/check_ledger.py                              # read-only check
    uv run python scripts/check_ledger.py --purge-idempotency          # also says what it would do
    uv run python scripts/check_ledger.py --purge-idempotency --yes    # and deletes old keys

Exit code: 0 clean, 1 violations found, 2 the check or the purge could not run.
Runs as app_backend through the container's pool (DB__DSN). The cron arrives in M6.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sentry_sdk  # noqa: E402
import structlog  # noqa: E402
from sentry_sdk.integrations.logging import ignore_logger  # noqa: E402

PURGE_HOURS = 24
MAX_IDS = 10  # of each kind, in the log line
LOGGER = "check_ledger"
VIOLATION = "credits.invariant_violation"

_log = structlog.get_logger(LOGGER)


def _build() -> Any:
    from app.container import build_container
    from app.observability.logging import configure_logging
    from app.observability.sentry import init_sentry

    container = build_container()
    configure_logging(container.settings.obs)
    init_sentry(container.settings)
    # Sentry would turn each error log into a second event beside the explicit capture.
    ignore_logger(LOGGER)
    return container


def check(audit: Any) -> int:
    """Log and report what disagrees; 1 if anything does, else 0."""
    drift = audit.balance_drift()
    stuck = audit.stuck_holds()
    print(f"{len(drift)} drifting balances, {len(stuck)} stuck holds")
    if not drift and not stuck:
        return 0
    _log.error(
        VIOLATION,
        drift_count=len(drift),
        stuck_count=len(stuck),
        drift=[asdict(d) for d in drift[:MAX_IDS]],
        reservation_ids=[h.reservation_id for h in stuck[:MAX_IDS]],
    )
    with sentry_sdk.new_scope() as scope:
        # The Sentry scrubber drops message text, so the tag is what names the event.
        scope.set_tag("check", VIOLATION)
        scope.fingerprint = [VIOLATION]
        sentry_sdk.capture_message(VIOLATION, level="error")
    return 1


def _failed(exc: Exception) -> int:
    _log.error("credits.invariant_check_failed", error_type=type(exc).__name__)
    sentry_sdk.capture_exception(exc)
    return 2


def main(argv: Sequence[str] | None = None, *, build: Callable[[], Any] = _build) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--purge-idempotency",
        action="store_true",
        help=f"delete idempotency keys older than {PURGE_HOURS} hours",
    )
    parser.add_argument("--yes", action="store_true", help="actually delete them")
    args = parser.parse_args(argv)
    try:
        container = build()
    except Exception as exc:
        return _failed(exc)
    try:
        code = check(container.ledger_audit)
        if args.purge_idempotency and args.yes:
            count = container.idempotency.purge_older_than(PURGE_HOURS)
            print(f"purged {count} idempotency keys")
        elif args.purge_idempotency:
            print(
                f"Would delete idempotency keys older than {PURGE_HOURS} hours. "
                "Re-run with --yes to do it."
            )
    except Exception as exc:
        return _failed(exc)
    finally:
        container.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
