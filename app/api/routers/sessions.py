import asyncio
from functools import partial
from typing import Any

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent_async
from app.api.schemas.sessions import HITLReplyRequest, StartSessionRequest
from app.api.start_gate import ensure_can_start, require_open_account
from app.container import Container
from app.domain.common import uuid7
from app.domain.credits.errors import InsufficientCredits
from app.domain.cv.minimums import check_minimums
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.parsing.input_validator import validate_jd
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.credits import NewSession
from app.ports.repositories import SessionRow
from app.services import history
from app.services.job_resume import NotWaiting, resume_job
from app.services.job_start import start_generation
from app.services.session_view import list_view, status_view

router = APIRouter()
_log = structlog.get_logger("pipeline")


def _pipeline_summary(c: Container, row: SessionRow) -> dict[str, Any] | None:
    """Live checkpoint summary, else the stored one. The poll must never fail on it.

    A finished session's checkpoints are deleted, so its stored summary is the record.
    """
    if row.status in TERMINAL_STATUSES and row.pipeline_summary is not None:
        return row.pipeline_summary
    try:
        summary = c.pipeline.summary(row.id)
        if summary:
            return summary.model_dump(mode="json")
    except Exception as exc:
        _log.error("pipeline.summary_failed", error_type=type(exc).__name__)
    return row.pipeline_summary


@router.post("/sessions/start", status_code=202)
async def start_session(
    body: StartSessionRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Start a CV generation session. Requires an Idempotency-Key.
    1. Validates JD
    2. Checks user has a profile that meets the minimums
    3. Prices the template, then creates the session, its queued job and the hold
    4. Queues the job for a worker and returns thread_id (the session id) and job_id
    """
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/start",
        {"body": body.model_dump(mode="json")},
        partial(_start_generation, c, user_id, body, idempotency_key or ""),
        required=True,
    )


async def _start_generation(
    c: Container, user_id: str, body: StartSessionRequest, idem_key: str
) -> tuple[int, dict[str, Any]]:
    await ensure_can_start(c)
    credits = c.credits_service
    available = 0
    with credit_problems(lambda: available):
        try:
            new, never_paid = await asyncio.to_thread(_priced_session, c, user_id, body)
            started = await start_generation(
                c, user_id, new, new.price_credits, idem_key, never_paid=never_paid
            )
        except InsufficientCredits:  # the 402 shows the balance: read it off the event loop
            available = await asyncio.to_thread(credits.available, user_id)
            raise
    return 202, {
        "thread_id": started.session_id,
        "job_id": started.job_id,
        "status": "running",  # the legacy view of a queued job
        "message": "CV generation started. Poll /sessions/{thread_id}/status to check progress.",
        "price": started.price,
        "balance": started.balance,
    }


def _chosen(body: StartSessionRequest) -> dict[str, Any]:
    """The wizard's optional choices; a plain start stores none of them."""
    chosen = {
        "deep_tailoring": body.deep_tailoring,
        "accent": body.accent,
        "locale": body.locale,
    }
    return {name: value for name, value in chosen.items() if value}


def _priced_session(
    c: Container, user_id: str, body: StartSessionRequest
) -> tuple[NewSession, bool]:
    """Validate the request and price it: the session a start inserts, and whether its user has
    never paid. One read of the database; writes nothing."""
    jd_check = validate_jd(body.job_description)
    if not jd_check.is_valid:
        raise AppError(
            "JD_INVALID",
            400,
            "Job description not usable",
            jd_check.user_message,
            reason=jd_check.error_code,
        )

    context = c.credits_service.start_context(user_id)
    require_open_account(context.account)
    profile = context.profile
    if not profile:
        raise AppError(
            "PROFILE_MISSING",
            400,
            "No profile yet",
            "Please complete your profile first before generating a CV",
        )

    # The profile must meet the generation minimums (spec 08 H1)
    missing = check_minimums(profile_to_universal_cv(profile).cv)
    if missing:
        raise AppError(
            "PROFILE_INCOMPLETE",
            422,
            "Profile incomplete",
            "Add your name, one contact and at least one job or education entry first.",
            missing=missing,
        )

    template_id, price = c.credits_service.priced_in(
        context, body.template_id, bool(body.cover_letter), body.deep_tailoring
    )
    if body.quoted_price is not None and body.quoted_price != price.total:
        raise AppError(
            "PRICE_CHANGED",
            409,
            "Price changed",
            "The price has changed. Confirm the new price to continue.",
            price=price.total,
        )
    new = NewSession(
        user_id=user_id,
        session_id=uuid7(),
        jd_text=body.job_description,
        source_cv={k: v for k, v in profile.items() if k != "user_id"},
        options={
            "cover_letter": bool(body.cover_letter),
            "cover_letter_tone": body.cover_letter_tone,
            "cover_letter_length": body.cover_letter_length,
            **_chosen(body),
        },
        template_id=template_id,
        paid_tier=price.tier,
        price_credits=price.total,
    )
    return new, context.never_paid


@router.post("/sessions/{thread_id}/reply")
async def hitl_reply(
    thread_id: str,
    body: HITLReplyRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    User submits answers to HITL gap questions.
    The same job goes back on the queue with the answers; a worker resumes it.
    """
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/reply",
        {"thread_id": thread_id, "body": body.model_dump(mode="json")},
        partial(_resume_with_answers, c, user_id, thread_id, body),
        required=False,
    )


async def _resume_with_answers(
    c: Container, user_id: str, thread_id: str, body: HITLReplyRequest
) -> tuple[int, dict[str, Any]]:
    session = await asyncio.to_thread(require_session, c, user_id, thread_id)
    try:
        resumed = await resume_job(c, user_id, session, "resume", {"reply": body.to_reply()})
    except NotWaiting:
        raise HTTPException(
            status_code=400, detail="Session is not waiting for your input"
        ) from None
    return 200, {
        "status": "resumed",
        "message": "Pipeline resumed. Keep polling /status",
        "job_id": resumed.job_id,
    }


@router.get("/sessions/{thread_id}/status")
def session_status(
    thread_id: str, authorization: str = Header(None), c: Container = Depends(get_container)
):
    """
    Poll this endpoint every few seconds to check progress.
    Returns current status + scores when complete.
    """
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)
    return {**status_view(c, user_id, session), "pipeline": _pipeline_summary(c, session)}


@router.get("/sessions")
def list_sessions(
    limit: int = Query(50, ge=1, le=50),
    cursor: str | None = Query(None, max_length=200),
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """The logged-in user's past CV generations, newest first, a page at a time."""
    user_id = require_user_id(c, authorization)
    try:
        rows, next_cursor = history.page(c, user_id, limit, cursor)
    except history.BadCursor:
        raise AppError("INVALID_CURSOR", 400, "Bad cursor", "Reload the list.") from None
    return {"sessions": [list_view(c, user_id, s) for s in rows], "next_cursor": next_cursor}
