import asyncio
from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import RedirectResponse

from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent_async
from app.api.routers.previews import render_errors
from app.api.schemas.cover_letters import (
    CoverLetterConfirmRequest,
    CoverLetterEditRequest,
    CoverLetterOptionsRequest,
)
from app.container import Container
from app.domain.trust.letter import LetterClaim
from app.rendering.render_service import RenderBusy
from app.services import letter_review, letter_save
from app.services.job_resume import NotWaiting, resume_job
from app.services.pdf_links import signed_pdf_url

router = APIRouter()
UNCHECKED = "Check the marked sentences in your letter before downloading it."


def _claims(claims: list[LetterClaim]) -> dict[str, Any]:
    return {"claims": [asdict(claim) for claim in claims]}


@router.get("/sessions/{thread_id}/cover-letter/check")
def check_cover_letter(
    thread_id: str, authorization: str = Header(None), c: Container = Depends(get_container)
):
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)
    return _claims(letter_review.open_letter_claims(c, user_id, session))


@router.post("/sessions/{thread_id}/cover-letter/confirm")
def confirm_cover_letter(
    thread_id: str,
    body: CoverLetterConfirmRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """The person says these statements are true."""
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)
    return _claims(letter_review.confirm(c, user_id, session, body.ids))


@router.post("/sessions/{thread_id}/cover-letter-options")
async def submit_cover_letter_options(
    thread_id: str,
    body: CoverLetterOptionsRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Submit tone + length for cover letter generation.
    Called when the pipeline paused at cover_letter_hitl waiting for these options.
    The same job goes back on the queue; a worker writes the letter and finalises the session.
    """
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/cover-letter-options",
        {"thread_id": thread_id, "body": body.model_dump(mode="json")},
        partial(_resume_with_options, c, user_id, thread_id, body),
        required=False,
    )


async def _resume_with_options(
    c: Container, user_id: str, thread_id: str, body: CoverLetterOptionsRequest
) -> tuple[int, dict[str, Any]]:
    session = await asyncio.to_thread(require_session, c, user_id, thread_id)
    tone = body.tone if body.tone in ("formal", "conversational") else "formal"
    length = body.length if body.length in ("short", "standard") else "standard"
    options = {"tone": tone, "length": length}
    try:
        resumed = await resume_job(c, user_id, session, "resume_cover_letter", options)
    except NotWaiting:
        raise HTTPException(
            status_code=400, detail="Session is not waiting for cover letter options"
        ) from None
    return 200, {
        "status": "resumed",
        "message": "Generating cover letter. Keep polling /status.",
        "job_id": resumed.job_id,
    }


@router.post("/sessions/{thread_id}/cover-letter")
def save_cover_letter_edit(
    thread_id: str,
    body: CoverLetterEditRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """
    Save a user-edited cover letter draft (plain text).
    Makes its PDF again first: when that fails, nothing is saved.
    """
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)
    if session.status != "succeeded":
        raise AppError(
            "SESSION_NOT_FINISHED", 409, "Not finished", "This is ready once the CV is finished."
        )
    try:
        pages = letter_save.save_letter(c, user_id, session, body.text)
    except letter_save.LetterEmpty:
        raise AppError("LETTER_EMPTY", 422, "Empty letter", "Write the letter first.") from None
    except letter_save.LetterTooLong:
        raise AppError(
            "LETTER_TOO_LONG", 422, "Letter too long", "Use at most 6,000 characters."
        ) from None
    except letter_save.LetterRenderFailed:
        raise AppError(
            "LETTER_RENDER_FAILED",
            502,
            "Not saved",
            "The PDF could not be made. Your earlier letter is unchanged.",
        ) from None
    except RenderBusy as exc:
        raise render_errors(exc) from None
    return {"message": "Cover letter saved successfully", "has_pdf": True, "page_count": pages}


@router.get("/sessions/{thread_id}/cover-letter.pdf")
def download_cover_letter_pdf(
    thread_id: str, authorization: str = Header(None), c: Container = Depends(get_container)
):
    """
    Download the cover letter PDF for a completed session.
    Redirects to a fresh short-lived signed URL.
    """
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)

    if letter_review.open_letter_claims(c, user_id, session):
        raise AppError("LETTER_UNCHECKED", 409, "Check the letter", UNCHECKED)

    pdf_url = signed_pdf_url(c, user_id, session.cover_letter_pdf_path)
    if not pdf_url:
        raise HTTPException(
            status_code=404,
            detail="No cover letter PDF found for this session. "
            "Either it was not requested or generation failed.",
        )

    return RedirectResponse(url=pdf_url)
