"""One page of a person's past CVs. The cursor is the last row shown: (created_at, id)."""

import base64
import binascii
from datetime import datetime

from app.container import Container
from app.ports.repositories import SessionRow, is_uuid


class BadCursor(Exception):
    pass


def _encode(row: SessionRow) -> str:
    text = f"{row.created_at.isoformat() if row.created_at else ''}|{row.id}"
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _decode(cursor: str) -> tuple[datetime, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        at, _, session_id = base64.urlsafe_b64decode(padded).decode().partition("|")
        when = datetime.fromisoformat(at)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise BadCursor from None
    if not is_uuid(session_id):
        raise BadCursor
    return when, session_id


def page(
    c: Container, user_id: str, limit: int, cursor: str | None
) -> tuple[list[SessionRow], str | None]:
    before = _decode(cursor) if cursor else None
    rows = c.sessions.list_for_user(user_id, limit + 1, before)  # one extra: is there more?
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, _encode(rows[-1]) if more else None
