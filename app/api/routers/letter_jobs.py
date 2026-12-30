"""Order a cover letter for a finished CV."""

import asyncio
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent_async
from app.api.schemas.cover_letters import CoverLetterOrderRequest
from app.api.start_gate import ensure_can_start, require_open_account
from app.container import Container
from app.domain.jobs.errors import LetterInProgress
from app.services import letter_job

router = APIRouter()


@router.post("/sessions/{thread_id}/cover-letter/generate", status_code=202)
async def order_cover_letter(
    thread_id: str,
    body: CoverLetterOrderRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """Hold the price and queue the job; the CV stays as it is."""
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/cover-letter/generate",
        {"thread_id": thread_id, "body": body.model_dump(mode="json")},
        partial(_order, c, user_id, thread_id, body),
        required=True,
    )


def _conflict(code: str, title: str, detail: str, **extras: Any) -> AppError:
    return AppError(code, 409, title, detail, **extras)


async def _order(
    c: Container, user_id: str, thread_id: str, body: CoverLetterOrderRequest
) -> tuple[int, dict[str, Any]]:
    session = await asyncio.to_thread(require_session, c, user_id, thread_id)
    if session.status != "succeeded":
        raise _conflict("SESSION_NOT_FINISHED", "Not finished", "Wait for the CV to finish.")
    require_open_account(await asyncio.to_thread(c.accounts.get, user_id))
    await ensure_can_start(c)
    available = await asyncio.to_thread(c.credits_service.available, user_id)
    try:
        with credit_problems(lambda: available):
            started = await letter_job.start_letter(
                c, user_id, session, body.tone, body.length, body.quoted_price
            )
    except letter_job.LetterExists:
        raise _conflict("LETTER_EXISTS", "Letter exists", "This CV already has a letter.") from None
    except LetterInProgress:
        detail = "A letter is being written for this CV."
        raise _conflict("LETTER_IN_PROGRESS", "Already writing", detail) from None
    except letter_job.LetterUnavailable:
        detail = "This CV is too old for a new letter. Make the CV again to get one."
        raise _conflict("LETTER_UNAVAILABLE", "Not available", detail) from None
    except letter_job.PriceChanged as exc:
        detail = "The price changed. Check it and confirm again."
        raise _conflict("PRICE_CHANGED", "Price changed", detail, price=exc.price) from None
    return 202, {"job_id": started.job_id, "price": started.price, "balance": started.balance}
