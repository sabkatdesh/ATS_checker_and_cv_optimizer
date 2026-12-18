"""Arq tasks: carry a paused job on with the reply stored in `jobs.input`."""

from typing import Any

from app.pipeline.runner import JobRunner


async def resume(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    await JobRunner(ctx["c"]).run(job_id, "resume", enqueue_seq)


async def resume_cover_letter(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    await JobRunner(ctx["c"]).run(job_id, "resume_cover_letter", enqueue_seq)
