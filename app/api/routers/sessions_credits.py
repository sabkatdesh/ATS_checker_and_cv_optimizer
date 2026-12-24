"""Session actions that move credits."""

import asyncio
from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent, run_idempotent_async
from app.api.routers.jobs import cancel_status
from app.api.routers.previews import render_errors
from app.api.schemas.sessions import SwitchTemplateRequest
from app.container import Container
from app.domain.jobs.errors import JobNotCancellable
from app.rendering.overflow import RenderTooLong
from app.rendering.render_service import RenderBusy
from app.services.job_cancel import request_cancel
from app.services.template_switch import (
    RenderFailed,
    RerenderUnavailable,
    SessionNotFinished,
    SessionNotFound,
    switch_template,
)

router = APIRouter()


@router.post("/sessions/{thread_id}/cancel")
async def cancel(
    thread_id: str,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Stop a generation: the session's job is cancelled (the same as POST /jobs/{id}/cancel).
    A running job answers 202 and settles when it stops; a queued or paused one ends here and
    returns the unused credits.
    """
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /sessions/{id}/cancel",
        {"thread_id": thread_id},
        partial(_cancel, c, user_id, thread_id),
        required=False,
    )


async def _cancel(c: Container, user_id: str, thread_id: str) -> tuple[int, dict[str, Any]]:
    session = await asyncio.to_thread(require_session, c, user_id, thread_id)
    job = await asyncio.to_thread(c.jobs.for_session, user_id, session.id)
    if job is None:  # a session with no job has no run to stop
        raise JobNotCancellable
    reply = await request_cancel(c, user_id, job.id)
    body: dict[str, Any] = {"status": reply.status}
    if reply.refund is not None:
        body["credits_returned"] = reply.refund.released
    return cancel_status(reply), body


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
        {"thread_id": thread_id, **req.model_dump(exclude_none=True)},
        partial(_switch, c, user_id, thread_id, req),
        required=True,
    )


def _switch(
    c: Container, user_id: str, thread_id: str, req: SwitchTemplateRequest
) -> tuple[int, dict[str, Any]]:
    try:
        with credit_problems(partial(c.credits_service.available, user_id)):
            result = switch_template(c, user_id, thread_id, req.template_id, req.accent, req.locale)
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
    except (RenderBusy, RenderTooLong) as exc:
        raise render_errors(exc) from None
    except RenderFailed:
        raise AppError(
            "RENDER_FAILED",
            502,
            "Render failed",
            "The PDF could not be created. Trying again will not charge you twice.",
        ) from None
    return 200, asdict(result)
