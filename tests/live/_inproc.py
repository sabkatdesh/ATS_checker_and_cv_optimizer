"""Helpers for what runs inside the pytest process on real Postgres and Redis db 15."""

import asyncio
from collections.abc import Coroutine
from typing import Any

from app.container import Container
from app.domain.common import uuid7
from app.ports.credits import NewSession
from app.ports.jobs import JobRow
from app.services.job_start import start_generation
from tests.integration.test_pipeline_offline_fake import JD

PRICE = 8


def run[T](c: Container, work: Coroutine[Any, Any, T]) -> T:
    """On the selector loop (async psycopg needs it on Windows, the worker uses it too); the
    container's Redis clients belong to this loop, so they are closed with it."""

    async def main() -> T:
        try:
            return await work
        finally:
            await c.aclose_job_clients()
            c._queue = c._bus = c._limiter = None  # noqa: SLF001 - rebuilt on the next loop

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(main())


def new_session(user_id: str, price: int = PRICE, **options: Any) -> NewSession:
    return NewSession(
        user_id=user_id,
        session_id=uuid7(),
        jd_text=JD,
        source_cv={"full_name": "Jane Example"},
        options={"cover_letter": False, **options},
        template_id="classic",
        paid_tier="standard",
        price_credits=price,
    )


async def start(c: Container, user_id: str, price: int = PRICE, **options: Any) -> JobRow:
    """A queued generate job with its session and hold, as POST /sessions/start makes it."""
    new = new_session(user_id, price, **options)
    started = await start_generation(c, user_id, new, price, f"m6live-{new.session_id}")
    return current(c, started.job_id)


def current(c: Container, job_id: str) -> JobRow:
    job = c.jobs.get_any(job_id)
    assert job is not None
    return job


def claim(c: Container, job: JobRow, progress: str = "analysed") -> JobRow:
    """The job as a worker that got as far as `progress` holds it."""
    claimed = c.jobs.claim(job.id, job.enqueue_seq, c.job_clock.now())
    assert claimed is not None and job.session_id is not None
    assert c.sessions.transition(job.user_id, job.session_id, "queued", None, "running")
    c.jobs.set_progress(job.id, None, progress, c.job_clock.now())
    return current(c, job.id)
