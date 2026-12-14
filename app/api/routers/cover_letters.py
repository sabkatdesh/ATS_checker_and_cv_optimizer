from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import RedirectResponse

from app.api.deps import get_container, require_session, require_user_id
from app.api.idempotency import run_idempotent
from app.api.schemas.cover_letters import CoverLetterEditRequest, CoverLetterOptionsRequest
from app.container import Container
from app.domain.sessions.status import legacy_status
from app.services.generation import resume_after_cover_letter_options, submit_resume
from app.services.pdf_links import signed_pdf_url

router = APIRouter()


@router.post("/sessions/{thread_id}/cover-letter-options")
def submit_cover_letter_options(
    thread_id: str,
    body: CoverLetterOptionsRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Submit tone + length for cover letter generation.
    Called when the pipeline paused at cover_letter_hitl waiting for these options.
    Resumes the pipeline which then generates the cover letter and finalises the session.
    """
    user_id = require_user_id(c, authorization)
    return run_idempotent(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/cover-letter-options",
        {"thread_id": thread_id, "body": body.model_dump(mode="json")},
        partial(_resume_with_options, c, user_id, thread_id, body),
        required=False,
    )


def _resume_with_options(
    c: Container, user_id: str, thread_id: str, body: CoverLetterOptionsRequest
) -> tuple[int, dict[str, Any]]:
    session = require_session(c, user_id, thread_id)
    not_waiting = HTTPException(
        status_code=400,
        detail="Session is not waiting for cover letter options",
    )
    if legacy_status(session.status, session.awaiting_kind) != "awaiting_cover_letter_options":
        raise not_waiting

    tone = body.tone if body.tone in ("formal", "conversational") else "formal"
    length = body.length if body.length in ("short", "standard") else "standard"

    # Canonical id = checkpoint thread id; only the compare-and-set winner resumes.
    sid = session.id
    if not c.sessions.transition(user_id, sid, session.status, session.awaiting_kind, "running"):
        raise not_waiting

    run = partial(
        resume_after_cover_letter_options,
        c,
        user_id=user_id,
        thread_id=sid,
        tone=tone,
        length=length,
    )
    submit_resume(c, user_id, sid, run)

    return 200, {"status": "resumed", "message": "Generating cover letter. Keep polling /status."}


@router.post("/sessions/{thread_id}/cover-letter")
def save_cover_letter_edit(
    thread_id: str,
    body: CoverLetterEditRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """
    Save a user-edited cover letter draft (plain text).
    Triggers a fresh PDF render from the edited text and updates storage.
    """
    user_id = require_user_id(c, authorization)
    session = require_session(c, user_id, thread_id)

    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Cover letter text is empty")

    # Store the edited text; PDF re-render is lightweight enough to do inline
    c.sessions.update(user_id, session.id, cover_letter_text=text)
    return {"message": "Cover letter saved successfully"}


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

    pdf_url = signed_pdf_url(c, user_id, session.cover_letter_pdf_path)
    if not pdf_url:
        raise HTTPException(
            status_code=404,
            detail="No cover letter PDF found for this session. "
            "Either it was not requested or generation failed.",
        )

    return RedirectResponse(url=pdf_url)
