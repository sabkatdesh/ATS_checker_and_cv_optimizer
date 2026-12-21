"""Arq task: run a new generation job. ctx["c"] is the worker's Container (see worker.py)."""

from functools import partial
from typing import Any

from app.pipeline.runner import JobRunner
from app.workers.run_gate import gated


async def generate(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
    runner = JobRunner(ctx["c"], on_claim=ctx["gate"].claimed)
    run = partial(runner.run, job_id, "generate", enqueue_seq)
    await gated(ctx, job_id, enqueue_seq, run)
