"""Ordering a cover letter for a finished CV: one hold and one job, then the queue."""

import asyncio
from dataclasses import dataclass

from app.container import Container
from app.domain.common import uuid7
from app.domain.jobs.errors import LetterInProgress
from app.ports.jobs import FIRST_SEQ, JobRow
from app.ports.repositories import SessionRow
from app.services.evidence import load_evidence
from app.services.job_settle import handover_status
from app.services.job_start import abandon_job, enqueue_error_code


class LetterExists(Exception):  # noqa: N818 - maps to LETTER_EXISTS
    """This CV has a letter; editing it is free."""


class LetterUnavailable(Exception):  # noqa: N818 - maps to LETTER_UNAVAILABLE
    """A CV from before the job post's analysis was kept."""


class PriceChanged(Exception):  # noqa: N818 - maps to PRICE_CHANGED
    def __init__(self, price: int) -> None:
        super().__init__("price changed")
        self.price = price


@dataclass(frozen=True)
class LetterStart:
    job_id: str
    price: int
    balance: int  # left to spend right after the hold


async def start_letter(
    c: Container, user_id: str, session: SessionRow, tone: str, length: str, quoted_price: int
) -> LetterStart:
    """`session` is the user's own finished one. Raises the errors above, LetterInProgress,
    CreationRateLimited, QueueUnavailable and the credit errors."""
    if session.cover_letter_text is not None or session.cover_letter_pdf_path:
        raise LetterExists
    if not session.tailored_cv or load_evidence(session) is None:
        raise LetterUnavailable
    price = c.pricing.options.cover_letter
    if quoted_price != price:
        raise PriceChanged(price)
    latest = await asyncio.to_thread(c.jobs.letter_for_session, user_id, session.id)
    if latest is not None and latest.status == "succeeded":
        if await asyncio.to_thread(handover_status, c, latest, False) == "running":
            raise LetterInProgress
    await c.queue.ping()
    now = c.job_clock.now()
    job = JobRow(
        id=uuid7(),
        session_id=session.id,
        user_id=user_id,
        kind="cover_letter",
        status="queued",
        enqueue_seq=FIRST_SEQ,
        input={"tone": tone, "length": length},
        created_at=now,
        enqueued_at=now,
    )
    per_hour = c.settings.limits.job_creations_per_hour
    held = await asyncio.to_thread(c.letter_start.start, job, price, per_hour)
    try:
        await c.queue.enqueue("cover_letter", job.id, enqueue_seq=FIRST_SEQ)
    except Exception as exc:
        args = (c, job.id, enqueue_error_code(exc))
        if await asyncio.to_thread(abandon_job, *args):
            await asyncio.to_thread(c.credits_service.release, held.reservation_id)
            raise
    return LetterStart(job.id, price, held.available)
