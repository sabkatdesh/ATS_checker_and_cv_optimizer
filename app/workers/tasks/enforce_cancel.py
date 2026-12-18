"""Arq task, deferred by the cancel request: the hard stop of a job that is still cancelling."""

from typing import Any

from app.services import job_cancel


async def enforce_cancel(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    # enqueue_seq only names the delivery; the abort targets the job's current seq.
    await job_cancel.enforce_cancel(ctx["c"], job_id)
