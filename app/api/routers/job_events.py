"""GET /jobs/{id}/events: the job's progress as server-sent events (auth and ownership first)."""

import asyncio

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from app.api.deps import get_container, require_user_id
from app.api.sse import event_stream
from app.container import Container
from app.domain.jobs.errors import JobNotFound

router = APIRouter()
HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def parse_last_id(*candidates: str | None) -> int:
    """The first usable resume id (header before query); anything invalid counts as 0."""
    for raw in candidates:
        if raw is None:
            continue
        try:
            return max(int(raw.strip()), 0)
        except ValueError:
            return 0
    return 0


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    last_event_id_q: str | None = Query(None, alias="last_event_id"),
    last_event_id: str | None = Header(None),
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    job = await asyncio.to_thread(c.jobs.get, user_id, job_id)
    if job is None:
        raise JobNotFound
    stream = event_stream(
        c, user_id, job.id, parse_last_id(last_event_id, last_event_id_q), c.job_clock
    )
    return StreamingResponse(stream, media_type="text/event-stream", headers=HEADERS)
