"""Starting a profile import as a queued job.

Free (no reservation), and counted in the hourly creation limit but not the concurrency cap.
The CV text goes into `jobs.input`, never the queue; whatever ends the job clears it. The order
and the undo of a failed enqueue are those of `job_start.start_generation`.
"""

import asyncio

from app.container import Container
from app.domain.common import uuid7
from app.ports.jobs import FIRST_SEQ, JobRow
from app.services.job_start import abandon_job, enqueue_error_code


async def start_import(c: Container, user_id: str, cv_text: str, idem_key: str | None) -> str:
    """The new job's id. Raises QueueUnavailable and CreationRateLimited."""
    await c.queue.ping()  # down: nothing is written
    now = c.job_clock.now()
    job = JobRow(
        id=uuid7(),
        session_id=None,
        user_id=user_id,
        kind="import_profile",
        status="queued",
        input={"cv_text": cv_text},
        idempotency_key=idem_key,
        created_at=now,
        enqueue_seq=FIRST_SEQ,
        enqueued_at=now,
    )
    per_hour = c.settings.limits.job_creations_per_hour
    await asyncio.to_thread(c.jobs.create_limited, job, per_hour)
    try:
        await c.queue.enqueue("import_profile", job.id, enqueue_seq=FIRST_SEQ)
    except Exception as exc:
        if await asyncio.to_thread(abandon_job, c, job.id, enqueue_error_code(exc)):
            raise
    return job.id
