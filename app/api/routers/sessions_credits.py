"""Session actions that move credits."""

from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header

from app.api.deps import get_container, require_session, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.container import Container
from app.services.cancel import cancel_session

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
