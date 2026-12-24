"""Job routes: the polling view (the SSE fallback) and Stop. User-scoped: another user's job
is not found, never forbidden."""

import asyncio
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Header, Query

from app.api.deps import get_container, require_user_id
from app.api.idempotency import run_idempotent_async
from app.container import Container
from app.domain.jobs.errors import JobNotFound
from app.domain.jobs.events import RefundData
from app.ports.jobs import JobEventRow, JobRow
from app.services.job_cancel import CancelReply, request_cancel
from app.services.refunds import refund_now

router = APIRouter()
MAX_EVENTS = 500


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    after_seq: int | None = Query(None, ge=0),
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """The job's state; with `after_seq`, also its events after that seq (at most 500)."""
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    job = await asyncio.to_thread(c.jobs.get, user_id, job_id)
    if job is None:
        raise JobNotFound
    history = await asyncio.to_thread(c.job_events.after, job.id, 0, MAX_EVENTS)
    body = job_view(job, history)
    body["refund_now"] = _dump(await asyncio.to_thread(refund_now, c, job))
    if after_seq is not None:
        newer = await asyncio.to_thread(c.job_events.after, job.id, after_seq, MAX_EVENTS)
        body["events"] = [_event(e) for e in newer]
    return body


def _dump(refund: RefundData | None) -> dict[str, int] | None:
    return refund.model_dump() if refund is not None else None


def job_view(job: JobRow, history: list[JobEventRow]) -> dict[str, Any]:
    return {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "stage": job.stage,
        "pct": _pct(job, history),
        "last_seq": job.event_seq,
        "refund_progress": job.refund_progress,
        "error_code": job.error_code,
        "session_id": job.session_id,
    }


def _pct(job: JobRow, history: list[JobEventRow]) -> int:
    if job.status == "succeeded":
        return 100
    shown = [e.payload.get("pct") for e in history if e.type == "progress"]
    return max((p for p in shown if isinstance(p, int)), default=0)


def _event(e: JobEventRow) -> dict[str, Any]:
    return {"seq": e.seq, "type": e.type, "data": e.payload}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """Stop a job: 202 while a running job stops, 200 once it is cancelled (with the refund)."""
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /jobs/{id}/cancel",
        {"job_id": job_id},
        partial(_cancel, c, user_id, job_id),
        required=False,
    )


async def _cancel(c: Container, user_id: str, job_id: str) -> tuple[int, dict[str, Any]]:
    reply = await request_cancel(c, user_id, job_id)
    return cancel_status(reply), {
        "job_id": job_id,
        "status": reply.status,
        "refund": reply.refund.model_dump() if reply.refund is not None else None,
    }


def cancel_status(reply: CancelReply) -> int:
    return 202 if reply.accepted else 200
