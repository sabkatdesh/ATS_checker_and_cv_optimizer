"""Draining a worker: let short runs finish, hand the others to the next worker.

Wired to Arq's on_shutdown. On a signal Arq has by then stopped picking jobs, waited
`job_completion_wait` for its tasks and cancelled the rest, so only the hand-over is left here.
Called directly (Windows sends no signal, and the tests), this does all three.

The hand-over burns no attempt: `requeue` (running -> queued, only for a claim that is still
this worker's, see RunGate.owns) writes `attempt - 1` in the same UPDATE, undoing the claim's
`+ 1`. The job is then enqueued under a new seq and the next worker carries on from the
checkpoint; an import starts over. If the queue is down the job stays queued and the reaper
enqueues it. A run cut off before it knew its claim had won is left to the reaper too.
"""

import asyncio
from typing import Any

import structlog

from app.container import Container
from app.workers.reaper_rules import requeue
from app.workers.run_gate import RunGate

_log = structlog.get_logger("worker")
_STOP_S = 5  # a cancelled run stops at its next await


async def graceful_shutdown(ctx: dict[str, Any], grace_s: float = 25) -> int:
    """Returns how many jobs were requeued."""
    gate: RunGate = ctx["gate"]
    c: Container = ctx["c"]
    gate.drain()
    if tasks := gate.tasks():
        await asyncio.wait(tasks, timeout=grace_s)
    if left := gate.tasks():
        for task in left:  # stopped first, so two workers never run one job
            task.cancel()
        await asyncio.wait(left, timeout=_STOP_S)
    requeued = 0
    for job_id, seq in gate.unfinished():
        try:
            requeued += await _hand_over(c, gate, job_id, seq)
        except Exception as exc:  # the reaper finds it by its heartbeat or in the queue
            _log.error("worker.requeue_failed", job_id=job_id, error_type=type(exc).__name__)
    _log.info("worker.drained", requeued=requeued)
    return requeued


async def _hand_over(c: Container, gate: RunGate, job_id: str, seq: int) -> bool:
    job = await asyncio.to_thread(c.jobs.get_any, job_id)
    if job is None or job.enqueue_seq != seq or not gate.owns(job):
        return False
    return await requeue(c, job, burn_attempt=False) == "requeued"
