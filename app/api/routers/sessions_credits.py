"""Session actions that move credits."""

from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.api.schemas.sessions import SwitchTemplateRequest
from app.container import Container
from app.services.cancel import cancel_session
from app.services.template_switch import (
    RenderFailed,
    RerenderUnavailable,
    SessionNotFinished,
    SessionNotFound,
    switch_template,
)

router = APIRouter()


@router.post("/sessions/{thread_id}/cancel")
def cancel(
    thread_id: str,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Stop a generation. A live run answers 202 and settles when it stops; a paused or
    orphaned session ends here and returns the unused credits.
    """
    user_id = require_user_id(c, authorization)
    return run_idempotent(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/cancel",
        {"thread_id": thread_id},
        partial(_cancel, c, user_id, thread_id),
        required=False,
    )


def _cancel(c: Container, user_id: str, thread_id: str) -> tuple[int, dict[str, Any]]:
    session = require_session(c, user_id, thread_id)
    reply = cancel_session(c, user_id, session)
    if reply is None:
        raise AppError(
            "JOB_NOT_CANCELLABLE",
            409,
            "Cannot cancel",
            "This generation can no longer be stopped.",
        )
    return reply


@router.post("/sessions/{thread_id}/template")
def change_template(
    thread_id: str,
    req: SwitchTemplateRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Re-render a finished CV in another template. Only the difference to a higher tier than
    already paid for is charged; the cover letter is not re-rendered.
    """
    user_id = require_user_id(c, authorization)
    return run_idempotent(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/template",
        {"thread_id": thread_id, "template_id": req.template_id},
        partial(_switch, c, user_id, thread_id, req.template_id),
        required=True,
    )


def _switch(
    c: Container, user_id: str, thread_id: str, template_id: str
) -> tuple[int, dict[str, Any]]:
    try:
        with credit_problems(partial(c.credits_service.available, user_id)):
            result = switch_template(c, user_id, thread_id, template_id)
    except SessionNotFound:
        raise HTTPException(status_code=404, detail="Session not found") from None
    except SessionNotFinished:
        raise AppError(
            "SESSION_NOT_FINISHED",
            409,
            "Not finished",
            "The template can be changed once the CV is ready.",
        ) from None
    except RerenderUnavailable:
        raise AppError(
            "RERENDER_UNAVAILABLE",
            409,
            "Cannot re-render",
            "This CV cannot be rendered again. Start a new generation.",
        ) from None
    except RenderFailed:
        raise AppError(
            "RENDER_FAILED",
            502,
            "Render failed",
            "The PDF could not be created. Trying again will not charge you twice.",
        ) from None
    return 200, asdict(result)
