"""Every route that starts paid work asks here first, before any credit is held."""

import asyncio

from app.api.errors import AppError
from app.container import Container

PAUSED = "New CVs are paused right now. Your credits are safe. Please try again tomorrow."


async def ensure_can_start(c: Container) -> None:
    verdict = await asyncio.to_thread(c.start_guard.check)
    if verdict.allowed:
        return
    extras = {"retry_after": verdict.retry_after_s} if verdict.retry_after_s else {}
    raise AppError("GENERATION_PAUSED", 503, "New CVs are paused", PAUSED, **extras)
