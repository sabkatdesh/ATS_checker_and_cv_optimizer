import asyncio
from datetime import timedelta

import pytest
from structlog.testing import capture_logs

from app.workers.heartbeat import heartbeat_loop
from tests.unit.workers.conftest import FakeSleep


def test_heartbeat_beats_every_interval(backend, c, job):
    start = backend.clock.now()
    sleep = FakeSleep(backend.clock, limit=3)
    beats: list = []
    real = backend.jobs.heartbeat

    def spy(job_id, enqueue_seq, now):
        beats.append(now)
        return real(job_id, enqueue_seq, now)

    backend.jobs.heartbeat = spy
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(heartbeat_loop(c, job.id, job.enqueue_seq, 15, sleep=sleep))
    assert sleep.calls == [15, 15, 15]
    assert beats == [start + timedelta(seconds=s) for s in (15, 30, 45)]
    assert backend.jobs.rows[job.id].heartbeat_at == start + timedelta(seconds=45)


def test_failed_beat_is_logged_and_the_loop_continues(backend, c, job):
    sleep = FakeSleep(backend.clock, limit=3)
    calls: list = []

    def flaky(job_id, enqueue_seq, now):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("postgres://user:secret@db down")
        return True

    backend.jobs.heartbeat = flaky
    with capture_logs() as logs, pytest.raises(asyncio.CancelledError):
        asyncio.run(heartbeat_loop(c, job.id, job.enqueue_seq, 15, sleep=sleep))
    assert len(calls) == 3
    failed = [e for e in logs if e["event"] == "job.heartbeat_failed"]
    assert failed == [
        {
            "event": "job.heartbeat_failed",
            "job_id": job.id,
            "error_type": "RuntimeError",
            "log_level": "warning",
        }
    ]


def test_heartbeat_stops_when_cancelled(c, job):
    async def main():
        task = asyncio.create_task(heartbeat_loop(c, job.id, job.enqueue_seq, 0.01))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
