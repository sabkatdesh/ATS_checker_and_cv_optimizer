"""Run queued jobs the way the Arq worker does, in-process: the real task functions on
MemoryQueue.run_until_idle, with ctx["c"] the app's Container.

`JobClient` is a TestClient that runs every due job after each request (auto_drain=False
stops it; drain() runs them by hand). `seed_job` puts a job row next to a seeded session.
"""

import asyncio
import threading
import uuid
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

from app.container import Container
from app.pipeline.runner import JobRunner
from app.ports.jobs import JobRow
from app.ports.queue import Handlers
from app.workers.run_gate import RunGate
from app.workers.tasks.cover_letter import cover_letter
from app.workers.tasks.enforce_cancel import enforce_cancel
from app.workers.tasks.generate import generate
from app.workers.tasks.import_profile import import_profile
from app.workers.tasks.resume import resume, resume_cover_letter

# What a cancel during each pause keeps (the hooks persist it before the pause).
PAUSE_PROGRESS = {"questions": "analysed", "cover_letter_options": "rewrite_started"}


def worker_handlers(c: Container, *, cooperative_cancel: bool = True) -> Handlers:
    c.queue.ctx.update(c=c, gate=RunGate(c.settings.queue.max_jobs))  # type: ignore[attr-defined]
    if cooperative_cancel:
        return {
            "generate": generate,
            "resume": resume,
            "resume_cover_letter": resume_cover_letter,
            "cover_letter": cover_letter,
            "import_profile": import_profile,
            "enforce_cancel": enforce_cancel,
        }

    def runner(task: Any) -> Any:
        async def run(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
            await JobRunner(c, cooperative_cancel=False).run(job_id, task, enqueue_seq)

        return run

    return {
        "generate": runner("generate"),
        "resume": runner("resume"),
        "resume_cover_letter": runner("resume_cover_letter"),
        "cover_letter": cover_letter,
        "import_profile": import_profile,
        "enforce_cancel": enforce_cancel,
    }


async def run_due(c: Container, **kwargs: Any) -> None:
    await c.queue.run_until_idle(worker_handlers(c, **kwargs))  # type: ignore[attr-defined]


def drain(c: Container) -> None:
    """Run every due job to the end. In a fresh thread, so it works under a running loop."""
    _in_thread(lambda: run_due(c))


class JobClient(TestClient):
    """A TestClient whose worker runs the due jobs after every request."""

    auto_drain = True

    def request(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        response = super().request(*args, **kwargs)
        if self.auto_drain:
            self.drain()
        return response

    def drain(self) -> None:
        drain(self.app.state.container)  # type: ignore[attr-defined]


def seed_job(
    backend: Any,
    user_id: str,
    session_id: str,
    status: str,
    *,
    awaiting_kind: str | None = None,
    refund_progress: str | None = None,
    reservation_id: str | None = None,
    expires_at: datetime | None = None,
    heartbeat_at: datetime | None = None,
    enqueue_seq: int = 1,
) -> JobRow:
    """A generate job for a seeded session; a paused one also gets a checkpoint to resume."""
    progress = refund_progress or PAUSE_PROGRESS.get(awaiting_kind or "", "not_analysed")
    job = JobRow(
        id=str(uuid.uuid4()),
        session_id=session_id,
        user_id=user_id,
        kind="generate",
        status=status,
        attempt=1 if status != "queued" else 0,
        enqueue_seq=enqueue_seq,
        refund_progress=progress,
        reservation_id=reservation_id,
        expires_at=expires_at,
        heartbeat_at=heartbeat_at,
        created_at=backend.clock.now(),
    )
    backend.jobs.insert(None, job)
    if status == "awaiting_input" and awaiting_kind is not None:
        node = "await_answers" if awaiting_kind == "questions" else "cover_letter_options"
        backend.pipeline.paused[session_id] = [node]
    return job


def _in_thread(coro_fn: Any) -> None:
    errors: list[BaseException] = []

    def run() -> None:
        try:
            asyncio.run(coro_fn())
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    if errors:
        raise errors[0]


def run_generation(
    c: Container,
    user_id: str,
    session_id: str,
    *,
    profile: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> JobRow:
    """What start + the worker do for a session already in the repo: a queued generate job,
    enqueued and run to its end (or its pause). Returns the job as it ended."""
    if profile is not None:
        c.master_profiles.upsert_default(user_id, profile)
    if options is not None:
        c.sessions.update(user_id, session_id, options=options)
    job_id = str(uuid.uuid4())
    row = JobRow(
        id=job_id,
        session_id=session_id,
        user_id=user_id,
        kind="generate",
        status="queued",
        created_at=c.job_clock.now(),
    )
    c.jobs.insert(None, row)

    async def go() -> None:
        seq = c.jobs.mark_enqueued(job_id, c.job_clock.now())
        await c.queue.enqueue("generate", job_id, enqueue_seq=seq)
        await run_due(c)

    _in_thread(go)
    ended = c.jobs.get_any(job_id)
    assert ended is not None  # noqa: S101 - test helper
    return ended


def answer(c: Container, user_id: str, session_id: str, reply: Any) -> JobRow:
    """What the reply route + the worker do: resume the paused job with `reply` and run it."""
    from app.services.job_resume import resume_job

    session = c.sessions.get(user_id, session_id)
    assert session is not None  # noqa: S101 - test helper

    async def go() -> None:
        await resume_job(c, user_id, session, "resume", {"reply": reply})
        await run_due(c)

    _in_thread(go)
    job = c.jobs.for_session(user_id, session_id)
    assert job is not None  # noqa: S101 - test helper
    return job
