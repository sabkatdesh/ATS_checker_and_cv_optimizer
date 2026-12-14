"""The opaque ledger page cursor: the (created_at, id) of the last row already sent.

It is not signed: the ledger query is scoped to the caller, so an edited cursor can only
move within the caller's own rows."""

import base64
from datetime import datetime

from app.api.errors import AppError

_MAX_ID = 2**63 - 1  # credit_ledger.id is a bigint


def encode_cursor(created_at: datetime, row_id: int) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{row_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    """Only text that encode_cursor() could have produced is accepted."""
    try:
        stamp, row_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        before = datetime.fromisoformat(stamp), int(row_id)
        if (
            before[0].tzinfo is None
            or not 0 < before[1] <= _MAX_ID
            or encode_cursor(*before) != cursor
        ):
            raise ValueError
    except ValueError:  # also bad base64 and bad UTF-8
        raise AppError(
            "INVALID_CURSOR", 422, "Invalid cursor", "Reload the list from the first page."
        ) from None
    return before
