from functools import partial
from typing import Any

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.api.schemas.sessions import HITLReplyRequest, StartSessionRequest
from app.container import Container
from app.domain.common import uuid7
from app.domain.cv.minimums import check_minimums
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.parsing.input_validator import validate_jd
from app.domain.sessions.status import TERMINAL_STATUSES, legacy_status
from app.ports.credits import NewSession
from app.ports.repositories import SessionRow
from app.services.credits import CreditsService
from app.services.generation import resume_after_answers, run_new_session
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
def start_session(
    body: StartSessionRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Start a CV generation session. Requires an Idempotency-Key.
    1. Validates JD
    2. Checks user has a profile that meets the minimums
    3. Prices the template, then creates the session and reserves the price
    4. Runs the pipeline in the background and returns thread_id (the session id)
    """
    user_id = require_user_id(c, authorization)
    return run_idempotent(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/start",
        {"body": body.model_dump(mode="json")},
        partial(_start_generation, c, user_id, body),
        required=True,
    )


def _start_generation(
    c: Container, user_id: str, body: StartSessionRequest
) -> tuple[int, dict[str, Any]]:
    jd_check = validate_jd(body.job_description)
    if not jd_check.is_valid:
        raise HTTPException(status_code=400, detail=jd_check.user_message)

    profile = c.master_profiles.get_default(user_id)
    if not profile:
        raise HTTPException(
            status_code=400, detail="Please complete your profile first before generating a CV"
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

    credits = c.credits_service
    thread_id = uuid7()
    with credit_problems(partial(credits.available, user_id)):
        template_id, price = credits.priced_template(
            user_id, body.template_id, body.cover_letter, deep_tailoring=False
        )
        if body.quoted_price is not None and body.quoted_price != price.total:
            raise AppError(
                "PRICE_CHANGED",
                409,
                "Price changed",
                "The price has changed. Confirm the new price to continue.",
                price=price.total,
            )
        reservation_id = credits.start(
            NewSession(
                user_id=user_id,
                session_id=thread_id,
                jd_text=body.job_description,
                source_cv={k: v for k, v in profile.items() if k != "user_id"},
                options={
                    "cover_letter": bool(body.cover_letter),
                    "cover_letter_tone": body.cover_letter_tone,
                    "cover_letter_length": body.cover_letter_length,
                },
                template_id=template_id,
                paid_tier=price.tier,
                price_credits=price.total,
            )
        )

    # The session and the hold are committed: nothing below may fail and leave them behind,
    # because an error frees the key and a retry would reserve a second time.
    balance = _balance_after_reserve(credits, user_id)
    run = partial(
        run_new_session,
        c,
        user_id=user_id,
        thread_id=thread_id,
        profile=profile,
        job_description=body.job_description,
        cover_letter=body.cover_letter,
        cover_letter_tone=body.cover_letter_tone,
        cover_letter_length=body.cover_letter_length,
    )
    try:
        # User polls /sessions/{thread_id}/status to check progress
        c.runner.submit(run)
    except Exception:
        _abandon_start(c, user_id, thread_id, reservation_id)
        raise

    return 202, {
        "thread_id": thread_id,
        "status": "running",
        "message": "CV generation started. Poll /sessions/{thread_id}/status to check progress.",
        "price": price.total,
        "balance": balance,
    }


def _balance_after_reserve(credits: CreditsService, user_id: str) -> int | None:
    """Available credits; None when the read fails, which must not undo a started run."""
    try:
        return credits.available(user_id)
    except Exception as exc:
        _log.error("credits.balance_read_failed", error_type=type(exc).__name__)
        return None


def _abandon_start(c: Container, user_id: str, thread_id: str, reservation_id: str) -> None:
    """The run was never scheduled: return the hold and fail the session, best effort."""
    steps = (
        partial(c.credits_service.release, reservation_id),
        partial(c.sessions.update, user_id, thread_id, status="failed"),
    )
    for step in steps:
        try:
            step()
        except Exception as exc:
            _log.error("generation.abandon_failed", error_type=type(exc).__name__)


@router.post("/sessions/{thread_id}/reply")
def hitl_reply(
    thread_id: str,
    body: HITLReplyRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    User submits answers to HITL gap questions.
    Resumes the pipeline from where it paused.
    """
    user_id = require_user_id(c, authorization)
    return run_idempotent(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/reply",
        {"thread_id": thread_id, "body": body.model_dump(mode="json")},
        partial(_resume_with_answers, c, user_id, thread_id, body),
        required=False,
    )


def _resume_with_answers(
    c: Container, user_id: str, thread_id: str, body: HITLReplyRequest
) -> tuple[int, dict[str, Any]]:
    session = require_session(c, user_id, thread_id)

    not_waiting = HTTPException(status_code=400, detail="Session is not waiting for your input")
    if legacy_status(session.status, session.awaiting_kind) != "awaiting_hitl":
        raise not_waiting
    # The canonical (lower-case) id is the checkpoint thread id; only the request that wins
    # the compare-and-set resumes, so a double submit cannot resume twice.
    sid = session.id
    if not c.sessions.transition(user_id, sid, session.status, session.awaiting_kind, "running"):
        raise not_waiting

    c.runner.submit(
        partial(
            resume_after_answers,
            c,
            user_id=user_id,
            thread_id=sid,
            reply=body.to_reply(),
        )
    )

    return 200, {"status": "resumed", "message": "Pipeline resumed. Keep polling /status"}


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
def list_sessions(authorization: str = Header(None), c: Container = Depends(get_container)):
    """Get all past CV generations for the logged-in user"""
    user_id = require_user_id(c, authorization)
    return {"sessions": [list_view(c, user_id, s) for s in c.sessions.list_for_user(user_id)]}
