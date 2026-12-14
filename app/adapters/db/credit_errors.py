"""Map the credit functions' rejections (errcode P0001 + message code) to domain errors."""

import re
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from app.adapters.db.errors import map_db_errors
from app.domain.credits.errors import AlreadySettled, CreditsRejected, InsufficientCredits

# Only a bare code is passed on; any other server text could carry data, so it is dropped.
_CODE = re.compile(r"[A-Z][A-Z_]*")


def _code(exc: psycopg.Error) -> str:
    lines = (exc.diag.message_primary or str(exc)).split()
    return lines[0] if lines and _CODE.fullmatch(lines[0]) else "REJECTED"


@contextmanager
def map_credit_errors(*, settling: bool = False, required: int | None = None) -> Iterator[None]:
    """`settling`: inside credits_settle a unique violation means another settle wrote the
    same ledger key first. `required`: the amount reported by InsufficientCredits."""
    with map_db_errors():
        try:
            yield
        except psycopg.errors.RaiseException as exc:
            code = _code(exc)
            if code == "INSUFFICIENT_CREDITS":
                raise InsufficientCredits(required) from None
            if code == "RESERVATION_SETTLED":
                raise AlreadySettled from None
            raise CreditsRejected(code) from None
        except psycopg.errors.UniqueViolation:
            if settling:
                raise AlreadySettled from None
            raise
