"""Stop: request_cancel by status, the refund by progress, the hard abort, the routes."""

import asyncio
from dataclasses import replace

import pytest

from app.domain.jobs.errors import JobNotCancellable, JobNotFound
from app.services import job_cancel
from app.services.job_finish import finish_succeeded
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A, USER_B
from tests.fakes.job_worker import run_due
from tests.integration.jobs.cancel_world import (
    captured_for,
    claim,
    client,
    ledger,
    new_world,
    start_job,
)
from tests.integration.jobs.runner_world import events, script
from tests.pipeline.scripted_gateway import Hang


def _cancel(c, job_id, user=USER_A):
    return asyncio.run(job_cancel.request_cancel(c, user, job_id))


def test_cancel_queued_releases_all():
    backend, c = new_world()
    job = start_job(c, price=8)
    reply = _cancel(c, job.id)
    assert (reply.status, reply.accepted) == ("cancelled", False)
    assert reply.refund is not None and reply.refund.model_dump() == {"captured": 0, "released": 8}
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert backend.credits.balance(USER_A) == (100, 0)
    assert ledger(backend, job) == [("reserve", 0, 8), ("release", 0, -8)]
    assert [e.type for e in events(backend, job)] == ["cancelled"]
    # A delivery that arrives anyway finds no queued job and runs nothing.
    asyncio.run(run_due(c))
    assert backend.jobs.rows[job.id].status == "cancelled"


@pytest.mark.parametrize("price", [8, 10, 12, 20])
@pytest.mark.parametrize("progress", ["not_analysed", "analysed", "rewrite_started"])
def test_refund_by_progress(progress, price):
    """A running job stops; whoever finishes it settles from the persisted progress."""
    backend, c = new_world()
    job = claim(backend, c, start_job(c, price), progress)
    reply = _cancel(c, job.id)
    assert (reply.status, reply.accepted, reply.refund) == ("cancelling", True, None)
    assert backend.jobs.rows[job.id].status == "cancelling"
    backend.clock.advance(c.settings.queue.stale_after_s + 1)  # the worker is gone
    asyncio.run(run_due(c))  # the deferred enforce_cancel
    captured = captured_for(price, progress)
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.credits.balance(USER_A) == (100 - captured, 0)
    assert events(backend, job)[-1].payload == {
        "refund": {"captured": captured, "released": price - captured}
    }


def test_cancel_awaiting_questions_captures_fee():
    backend, c = new_world(script(questions=True))
    job = start_job(c)
    asyncio.run(run_due(c))  # runs the real graph to the gap questions
    assert backend.jobs.rows[job.id].status == "awaiting_input"
    reply = _cancel(c, job.id)
    assert reply.status == "cancelled"
    assert reply.refund is not None and reply.refund.model_dump() == {"captured": 2, "released": 6}
    row = backend.sessions.raw(job.session_id)
    assert (row["status"], row["awaiting_kind"]) == ("cancelled", None)
    assert backend.credits.balance(USER_A) == (98, 0)


def test_cancel_twice_single_settle():
    backend, c = new_world()
    paused = start_job(c)
    _cancel(c, paused.id)
    before = ledger(backend, paused)
    again = _cancel(c, paused.id)
    assert (again.status, again.refund) == ("cancelled", None)
    assert ledger(backend, paused) == before
    # A running job: the second press reports `cancelling`, queues no second hard stop.
    running = claim(backend, c, start_job(c))
    assert _cancel(c, running.id).accepted is True
    second = _cancel(c, running.id)
    assert (second.status, second.accepted) == ("cancelling", False)
    assert [e.type for e in events(backend, running)] == ["cancelling"]
    backend.clock.advance(c.settings.queue.stale_after_s + 1)
    asyncio.run(run_due(c))
    assert backend.jobs.rows[running.id].status == "cancelled"
    settles = [k for k, _, _ in ledger(backend, running) if k != "reserve"]
    assert settles == ["release"]  # one settlement


def test_cancel_after_success_409():
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    assert asyncio.run(finish_succeeded(c, job)) is True
    before = ledger(backend, job)
    with pytest.raises(JobNotCancellable):
        _cancel(c, job.id)
    r = client(c).post(f"/jobs/{job.id}/cancel", headers=auth_header())
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ledger(backend, job) == before
    assert backend.jobs.rows[job.id].status == "succeeded"


def test_cancel_other_user_404():
    backend, c = new_world()
    job = start_job(c)
    with pytest.raises(JobNotFound):
        _cancel(c, job.id, user=USER_B)
    tc = client(c)
    r = tc.post(f"/jobs/{job.id}/cancel", headers=auth_header(TOKEN_B))
    assert (r.status_code, r.json()["code"]) == (404, "JOB_NOT_FOUND")
    assert tc.get(f"/jobs/{job.id}", headers=auth_header(TOKEN_B)).status_code == 404
    assert tc.post("/jobs/not-a-uuid/cancel", headers=auth_header()).status_code == 404
    assert backend.jobs.rows[job.id].status == "queued"
    assert backend.credits.balance(USER_B) == (0, 0)


def test_hard_abort_when_cooperative_disabled():
    """The worker ignores the flag (no watcher): 30s later enforce_cancel aborts the delivery,
    and the runner's CancelledError path ends the job cancelled with the refund by stage."""
    backend, c = new_world(script(rewrite=[Hang(30)]))
    job = start_job(c, price=8)

    async def main() -> None:
        worker = asyncio.create_task(run_due(c, cooperative_cancel=False))
        for _ in range(500):  # until the run hangs inside the rewrite
            await asyncio.sleep(0.01)
            if backend.jobs.rows[job.id].refund_progress == "rewrite_started":
                break
        reply = await job_cancel.request_cancel(c, USER_A, job.id)
        assert reply.accepted
        await asyncio.sleep(0.1)
        assert backend.jobs.rows[job.id].status == "cancelling"  # nobody listened
        backend.clock.advance(c.settings.queue.cancel_grace_s)
        await run_due(c, cooperative_cancel=False)  # runs the due enforce_cancel
        await asyncio.wait_for(worker, timeout=5)

    asyncio.run(main())
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert backend.credits.balance(USER_A) == (96, 0)  # rewrite started: 8 - ceil(4) kept
    assert [e.type for e in events(backend, job)][-1] == "cancelled"


def test_enforce_cancel_dead_worker_finalises():
    backend, c = new_world()
    job = claim(backend, c, start_job(c), "analysed")
    _cancel(c, job.id)
    # Within the stale window the worker may still stop it: the hard stop waits for it.
    backend.clock.advance(c.settings.queue.cancel_grace_s)
    asyncio.run(job_cancel.enforce_cancel(c, job.id))
    assert backend.jobs.rows[job.id].status == "cancelling"
    backend.clock.advance(c.settings.queue.stale_after_s)
    asyncio.run(job_cancel.enforce_cancel(c, job.id))
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)
    asyncio.run(job_cancel.enforce_cancel(c, job.id))  # a late repeat changes nothing
    assert backend.credits.balance(USER_A) == (98, 0)


def test_legacy_cancel_route_delegates():
    backend, c = new_world()
    tc = client(c)
    queued = start_job(c)
    r = tc.post(f"/sessions/{queued.session_id}/cancel", headers=auth_header())
    assert (r.status_code, r.json()) == (200, {"status": "cancelled", "credits_returned": 8})
    assert backend.jobs.rows[queued.id].status == "cancelled"
    running = claim(backend, c, start_job(c))
    r = tc.post(f"/sessions/{running.session_id}/cancel", headers=auth_header())
    assert (r.status_code, r.json()) == (202, {"status": "cancelling"})
    r = tc.post(f"/jobs/{running.id}/cancel", headers=auth_header())  # the same stop, new URL
    assert (r.status_code, r.json()) == (
        200,
        {"job_id": running.id, "status": "cancelling", "refund": None},
    )
    assert backend.jobs.rows[running.id].status == "cancelling"


def test_job_route_cancel_returns_the_refund():
    backend, c = new_world()
    job = start_job(c)
    r = client(c).post(f"/jobs/{job.id}/cancel", headers=auth_header())
    assert (r.status_code, r.json()) == (
        200,
        {"job_id": job.id, "status": "cancelled", "refund": {"captured": 0, "released": 8}},
    )


def test_bus_down_still_stops_through_the_db_flag():
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    c.bus.down = True  # type: ignore[attr-defined]
    assert _cancel(c, job.id).accepted is True
    row = backend.jobs.rows[job.id]
    assert row.status == "cancelling" and row.cancel_requested_at is not None


def test_cooperative_stop_through_the_worker_tasks():
    """The real task functions: the watcher sees the stop and the job ends cancelled."""
    backend, c = new_world(script(jd_extract=[Hang(30)]))
    job = start_job(c)

    async def main() -> None:
        worker = asyncio.create_task(run_due(c))
        await asyncio.sleep(0.3)
        await job_cancel.request_cancel(c, USER_A, job.id)
        await asyncio.wait_for(worker, timeout=10)

    asyncio.run(main())
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.credits.balance(USER_A) == (100, 0)


def test_runner_is_wired_into_the_generate_task():
    backend, c = new_world()
    job = start_job(c)
    asyncio.run(run_due(c))
    assert backend.jobs.rows[job.id].status == "succeeded"


def test_two_concurrent_stops_signal_once():
    """Both Stops read `running`; only the one whose CAS moved the job signals the worker."""
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    enqueued: list[str] = []
    real = backend.queue.enqueue

    async def spy(task, job_id, *, enqueue_seq, defer_s=0):
        enqueued.append(task)
        return await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)

    backend.queue.enqueue = spy  # type: ignore[method-assign]

    async def both():
        return await asyncio.gather(
            job_cancel.request_cancel(c, USER_A, job.id),
            job_cancel.request_cancel(c, USER_A, job.id),
        )

    replies = asyncio.run(both())
    assert sorted(r.accepted for r in replies) == [False, True]
    assert {r.status for r in replies} == {"cancelling"}
    assert [e.type for e in events(backend, job)] == ["cancelling"]
    assert enqueued == ["enforce_cancel"]


def test_the_first_stop_time_stands():
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    first = backend.clock.now()
    _cancel(c, job.id)
    backend.clock.advance(5)
    _cancel(c, job.id)
    backend.jobs.request_cancel(USER_A, job.id, backend.clock.now())  # even a raw CAS
    assert backend.jobs.rows[job.id].cancel_requested_at == first


def test_any_bus_error_still_stops_through_the_db_flag():
    backend, c = new_world()
    job = claim(backend, c, start_job(c))

    async def broken(job_id, ttl_s):
        raise RuntimeError("bus exploded")

    c.bus.set_cancel = broken  # type: ignore[method-assign]
    reply = _cancel(c, job.id)
    assert reply.accepted is True
    assert backend.jobs.rows[job.id].status == "cancelling"
    assert [e.type for e in events(backend, job)] == ["cancelling"]
    assert asyncio.run(backend.queue.exists(f"cancel:{job.id}:{job.enqueue_seq}"))


def test_a_cancelled_resume_drops_the_answers():
    backend, c = new_world()
    job = start_job(c)
    backend.jobs.rows[job.id] = replace(job, input={"reply": "secret answers"})
    assert _cancel(c, job.id).status == "cancelled"
    assert backend.jobs.rows[job.id].input is None


def test_the_hard_stop_is_queued_before_the_event_is_stored():
    """Its grace counts from the click, and a slow or lost event write must not hold it up."""
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    seen: list[list[str]] = []
    real = backend.queue.enqueue

    async def spy(task, job_id, *, enqueue_seq, defer_s=0):
        seen.append([e.type for e in events(backend, job)])
        return await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)

    backend.queue.enqueue = spy  # type: ignore[method-assign]
    assert _cancel(c, job.id).accepted
    assert seen == [[]]
    assert [e.type for e in events(backend, job)] == ["cancelling"]
