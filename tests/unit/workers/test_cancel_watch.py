import asyncio
from dataclasses import replace

from app.ports.llm import CancelToken
from app.workers.cancel_watch import watch_cancel
from tests.unit.workers.conftest import FakeSleep


def _spy_reads(backend):
    reads: list[int] = []
    real = backend.jobs.get_any

    def spy(job_id):
        reads.append(1)
        return real(job_id)

    backend.jobs.get_any = spy
    return reads


def test_watch_cancel_redis_then_db_fallback(backend, c, job):
    # Redis up: the flag is seen on the next 1s poll.
    sleep = FakeSleep(backend.clock)
    token = CancelToken()
    sleep.on_sleep.append(lambda n: c.bus.set_cancel(job.id, 60) if n == 2 else None)
    asyncio.run(watch_cancel(c, job.id, token, every_s=1.0, db_every_s=5.0, sleep=sleep))
    assert token.is_cancelled
    assert sleep.calls == [1.0, 1.0]

    # Redis down: the DB is read every 5s, and a cancel request there sets the token.
    c.bus.down = True  # type: ignore[attr-defined]
    reads = _spy_reads(backend)
    sleep = FakeSleep(backend.clock)
    token = CancelToken()
    now = backend.clock.now()

    def request_at_12s(n: int) -> None:
        if n == 12:
            backend.jobs.transition(job.id, "cancel", now, cancel_requested_at=now)

    sleep.on_sleep.append(request_at_12s)
    asyncio.run(watch_cancel(c, job.id, token, every_s=1.0, db_every_s=5.0, sleep=sleep))
    assert token.is_cancelled
    # DB reads at t=0, 5, 10, 15: the request at t=12 is seen at t=15.
    assert len(reads) == 4
    assert len(sleep.calls) == 15


def test_watch_cancel_keeps_polling_through_db_errors(backend, c, job):
    c.bus.down = True  # type: ignore[attr-defined]
    calls: list[int] = []

    def broken(job_id):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("db down")
        return replace(backend.jobs.rows[job.id], status="cancelling")

    backend.jobs.get_any = broken
    sleep = FakeSleep(backend.clock)
    token = CancelToken()
    asyncio.run(watch_cancel(c, job.id, token, every_s=1.0, db_every_s=5.0, sleep=sleep))
    assert token.is_cancelled and len(calls) == 3


def test_watch_cancel_returns_at_once_for_a_token_already_cancelled(c, job, backend):
    token = CancelToken()
    token.cancel()
    sleep = FakeSleep(backend.clock)
    asyncio.run(watch_cancel(c, job.id, token, sleep=sleep))
    assert sleep.calls == []
