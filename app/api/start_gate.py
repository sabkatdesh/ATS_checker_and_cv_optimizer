"""Every route that starts paid work asks here first, before any credit is held."""

import asyncio

from app.api.errors import AppError
from app.container import Container
from app.ports.account import AccountRow, accepted

PAUSED = "New CVs are paused right now. Your credits are safe. Please try again tomorrow."


def require_open_account(row: AccountRow) -> None:
    if row.delete_after is not None:
        detail = "Your account is set to be deleted. Keep it in Settings to make new CVs."
        raise AppError("ACCOUNT_CLOSING", 403, "Account closing", detail)
    if not accepted(row):
        detail = "Accept the Terms and Privacy Policy first."
        raise AppError("TERMS_REQUIRED", 403, "Accept the terms", detail)


async def ensure_can_start(c: Container) -> None:
    verdict = await asyncio.to_thread(c.start_guard.check)
    if verdict.allowed:
        return
    extras = {"retry_after": verdict.retry_after_s} if verdict.retry_after_s else {}
    raise AppError("GENERATION_PAUSED", 503, "New CVs are paused", PAUSED, **extras)
