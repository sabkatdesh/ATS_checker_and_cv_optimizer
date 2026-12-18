"""TEMPORARY shim for the legacy API tests (M6 Task 6): Tasks 7/8 replace it with JobRunner.

The start route only queues a `generate` job now. These tests used to rely on InlineRunner
running the pipeline inside the request, so `DrainingClient` runs every queued job right after
each request: the handler claims the job, moves the session queued -> running, calls the legacy
`run_new_session` inline and mirrors the session's outcome onto the job row.
"""

import asyncio
import threading
from contextlib import suppress
from typing import Any

from fastapi.testclient import TestClient

from app.container import Container
from app.domain.jobs.transitions import JobEvent
from app.ports.queue import Handlers
from app.services.generation import run_new_session

# Session outcome after the run -> the job events that mirror it.
_MIRROR: dict[str, tuple[JobEvent, ...]] = {
    "succeeded": ("succeed",),
    "failed": ("fail",),
    "cancelled": ("cancel", "confirm_cancel"),
    "awaiting_input": ("pause",),
}


def legacy_handlers(c: Container) -> Handlers:
    async def generate(ctx: dict[str, Any], job_id: str) -> None:
        await asyncio.to_thread(_generate, c, job_id)

    return {"generate": generate}


def _generate(c: Container, job_id: str) -> None:
    job = c.jobs.get_any(job_id)
    if job is None or job.session_id is None:
        return
    if c.jobs.claim(job_id, job.enqueue_seq, c.job_clock.now()) is None:
        return
    uid, sid = job.user_id, job.session_id
    if not c.sessions.transition(uid, sid, "queued", None, "running"):
        c.jobs.transition(job_id, "fail", c.job_clock.now(), error_code="SESSION_ENDED")
        return
    session = c.sessions.get(uid, sid)
    assert session is not None  # noqa: S101 - test shim
    options = session.options
    # Like a worker (and the old thread): a run's error never reaches the request.
    with suppress(Exception):
        run_new_session(
            c,
            user_id=uid,
            thread_id=sid,
            profile=c.master_profiles.get_default(uid) or {},
            job_description=session.jd_text or "",
            cover_letter=bool(options.get("cover_letter")),
            cover_letter_tone=options.get("cover_letter_tone"),
            cover_letter_length=options.get("cover_letter_length"),
        )
    ended = c.sessions.get(uid, sid)
    for event in _MIRROR.get(ended.status if ended else "failed", ()):
        c.jobs.transition(job_id, event, c.job_clock.now())


def drain(c: Container) -> None:
    """Run every due job to the end. In a fresh thread, so it works under a running loop."""
    queue = c.queue
    errors: list[BaseException] = []

    def run() -> None:
        try:
            asyncio.run(queue.run_until_idle(legacy_handlers(c)))  # type: ignore[attr-defined]
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    if errors:
        raise errors[0]


class DrainingClient(TestClient):
    """A TestClient that runs the queued jobs after every request (auto_drain=False stops it)."""

    auto_drain = True

    def request(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        response = super().request(*args, **kwargs)
        if self.auto_drain:
            self.drain()
        return response

    def drain(self) -> None:
        drain(self.app.state.container)  # type: ignore[attr-defined]
