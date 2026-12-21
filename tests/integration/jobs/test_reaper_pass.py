"""A whole reaper pass: one failing rule or job stops nothing else, two passes at once are safe."""

import asyncio
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
import structlog

from app.workers.reaper import reap
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import ledger, start_job
from tests.integration.jobs.reaper_world import (
    job_row,
    reap_once,
    reaper_world,
    session_of,
)
from tests.integration.jobs.runner_world import events


def test_rule_error_does_not_stop_others():
    backend, c = reaper_world()
    job = start_job(c)
    backend.clock.advance(1201)

    def boom(*args):
        raise RuntimeError("CANARY cv text")

    backend.jobs.stale_running = boom
    backend.job_events.prune = boom
    with structlog.testing.capture_logs() as logs:
        report = reap_once(c)
    assert (report.counts, report.errors) == ({"queue_timeout": 1}, 2)
    assert job_row(backend, job).status == "failed"
    failed = [e for e in logs if e["event"] == "reaper.rule_failed"]
    assert [e["error_type"] for e in failed] == ["RuntimeError", "RuntimeError"]
    assert "CANARY" not in str(logs)


def test_one_bad_job_does_not_stop_the_rest_of_its_rule():
    backend, c = reaper_world()
    bad = start_job(c)
    good = replace(bad, id=str(uuid.uuid4()), idempotency_key=None, session_id=None)
    backend.jobs.insert(None, good)
    backend.clock.advance(1201)
    real = backend.jobs.transition

    def boom(job_id, *args, **kw):
        if job_id == bad.id:
            raise RuntimeError("no")
        return real(job_id, *args, **kw)

    backend.jobs.transition = boom
    report = reap_once(c)
    assert (report.counts, report.errors) == ({"queue_timeout": 1}, 1)


def test_cancelled_error_is_not_swallowed():
    _, c = reaper_world()

    async def main() -> None:
        def cancelled(*args):
            raise asyncio.CancelledError

        c.jobs.stale_running = cancelled
        await reap({"c": c})

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main())


def test_two_reapers_at_once_settle_each_job_once():
    """Every worker may run the cron: the same world reaped twice at once ends one way."""
    backend, c = reaper_world()
    stale, lost, stopping, late, orphan = (_seed(backend, c) for _ in range(5))
    now = backend.clock.now()
    set_job = backend.jobs.rows.__setitem__
    old = now - timedelta(seconds=400)
    set_job(stale.id, replace(stale, status="running", attempt=1, heartbeat_at=old))
    set_job(lost.id, replace(lost, status="running", attempt=2, heartbeat_at=old))
    set_job(
        stopping.id,
        replace(
            stopping, status="cancelling", attempt=1, heartbeat_at=now,
            cancel_requested_at=old, refund_progress="analysed",
        ),
    )  # fmt: skip
    set_job(late.id, replace(late, enqueued_at=now - timedelta(seconds=700)))
    set_job(orphan.id, replace(orphan, status="failed", finished_at=old))
    for job in (stale, lost, stopping):
        session_of(backend, job)["status"] = "running"
    session_of(backend, orphan)["status"] = "failed"

    async def main():
        ctxs = [{"c": c, "reaper_seen": set()} for _ in range(2)]
        return await asyncio.gather(*(reap(ctx) for ctx in ctxs))

    reports = asyncio.run(main())
    assert [r.errors for r in reports] == [0, 0]
    ends = [job_row(backend, j).status for j in (stale, lost, stopping, late, orphan)]
    assert ends == ["queued", "failed", "cancelled", "queued", "failed"]
    for job in (stale, late):
        assert job_row(backend, job).enqueue_seq == job.enqueue_seq + 1  # one delivery each
        assert [k for k, _, _ in ledger(backend, job)] == ["reserve"]
    for job, kinds in ((lost, 1), (stopping, 2), (orphan, 1)):
        assert len(ledger(backend, job)) == 1 + kinds
    for job, kind in ((stale, "warning"), (lost, "error"), (stopping, "cancelled")):
        assert [e.type for e in events(backend, job)] == [kind]
    assert backend.credits.balance(USER_A) == (98, 16)
    for key in ("requeued", "worker_lost", "cancelled", "reenqueued"):
        assert sum(r.counts.get(key, 0) for r in reports) == 1


def _seed(backend, c):
    """A priced queued job past the per-user limits (the world holds several at once)."""
    parked = dict(backend.jobs.rows)
    backend.jobs.rows.clear()
    job = start_job(c)
    backend.jobs.rows.update(parked)
    return job
