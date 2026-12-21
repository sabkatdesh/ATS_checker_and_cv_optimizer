"""Arq tasks: carry a paused job on with the reply stored in `jobs.input`."""

from functools import partial
from typing import Any

from app.pipeline.runner import JobRunner
from app.workers.run_gate import gated


async def resume(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    runner = JobRunner(ctx["c"], on_claim=ctx["gate"].claimed)
    run = partial(runner.run, job_id, "resume", enqueue_seq)
    await gated(ctx, job_id, enqueue_seq, run)


async def resume_cover_letter(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    runner = JobRunner(ctx["c"], on_claim=ctx["gate"].claimed)
    run = partial(runner.run, job_id, "resume_cover_letter", enqueue_seq)
    await gated(ctx, job_id, enqueue_seq, run)
