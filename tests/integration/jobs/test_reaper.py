"""Reaper rules R1, R2 and R4 on a frozen clock: stale runs, lost deliveries, forced stops."""

import asyncio

from app.ports.queue import QueueUnavailable
from app.services.job_cancel import request_cancel
from app.services.job_finish import finish_failed
from app.services.job_resume import resume_job
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import claim, ledger, start_job
from tests.integration.jobs.reaper_world import (
    HOUR,
    crash,
    job_row,
    lose_delivery,
    paused_at_questions,
    queued_task,
    reap_once,
    reaper_world,
    session_of,
    work,
)
from tests.integration.jobs.runner_world import draft, events, script
from tests.pipeline.scripted_gateway import Hang

# -- R1 stale running -------------------------------------------------------------------------


def test_reap_stale_running_resumes_once(alerts):
    backend, c = reaper_world(script(rewrite=[Hang(30), draft(), draft()]))
    job = start_job(c)
    crash(backend, c, job)
    backend.clock.advance(89)
    assert reap_once(c).counts == {}  # not stale yet
    backend.clock.advance(2)
    assert reap_once(c).counts == {"requeued": 1}
    row = job_row(backend, job)
    assert (row.status, row.attempt, row.enqueue_seq) == ("queued", 1, job.enqueue_seq + 1)
    assert queued_task(backend, job) == "generate"
    warning = events(backend, job)[-1]
    assert (warning.type, warning.payload["code"]) == ("warning", "RECONNECTING")
    assert reap_once(c).counts == {}  # once
    work(c)  # jd_extract has no second scripted reply: only the checkpoint can finish it
    done = job_row(backend, job)
    assert (done.status, done.attempt) == ("succeeded", 2)
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]
    assert alerts == []


def test_a_stale_resume_keeps_its_reply_and_task():
    backend, c, job = paused_at_questions()
    session = c.sessions.get(USER_A, job.session_id)
    asyncio.run(resume_job(c, USER_A, session, "resume", {"reply": "answers"}))
    claim(backend, c, job_row(backend, job))
    backend.clock.advance(91)
    assert reap_once(c).counts == {"requeued": 1}
    assert job_row(backend, job).input == {"reply": "answers"}
    assert queued_task(backend, job) == "resume"
    work(c)
    assert job_row(backend, job).status == "succeeded"


def test_reap_second_stale_fails_full_refund(alerts):
    backend, c = reaper_world()
    job = start_job(c)
    claim(backend, c, job, "rewrite_started")
    backend.clock.advance(91)
    reap_once(c)
    claim(backend, c, job_row(backend, job), "rewrite_started")
    backend.clock.advance(91)
    assert reap_once(c).counts == {"worker_lost": 1}
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("failed", "WORKER_LOST")
    assert session_of(backend, job)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)
    assert events(backend, job)[-1].payload["code"] == "WORKER_LOST"
    assert alerts == [("job.worker_lost", "error")]


def test_a_stale_cancelling_job_is_cancelled():
    backend, c = reaper_world()
    job = start_job(c)
    claim(backend, c, job, "analysed")
    backend.clock.advance(91)
    asyncio.run(request_cancel(c, USER_A, job.id))
    assert reap_once(c).counts == {"cancelled": 1}
    assert job_row(backend, job).status == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)


def test_a_stop_pressed_as_the_reaper_requeues_still_lands():
    backend, c = reaper_world()
    job = start_job(c)
    claim(backend, c, job, "analysed")
    backend.clock.advance(91)
    real = backend.jobs.transition

    def stop_first(job_id, event, now, **kw):
        if event == "requeue":
            real(job_id, "cancel", now, cancel_requested_at=now)
        return real(job_id, event, now, **kw)

    backend.jobs.transition = stop_first
    assert reap_once(c).counts == {"cancelled": 1}
    assert job_row(backend, job).status == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)


def test_the_old_run_cannot_end_the_job_between_the_requeue_and_its_enqueue():
    backend, c = reaper_world()
    job = start_job(c)
    old = claim(backend, c, job, "analysed")
    backend.clock.advance(91)
    real, ends = c.queue.enqueue, []

    async def old_run_first(task, job_id, *, enqueue_seq, defer_s=0):
        ends.append(await finish_failed(c, old, "INTERNAL", if_seq=old.enqueue_seq))
        return await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)

    backend.queue.enqueue = old_run_first
    assert reap_once(c).counts == {"requeued": 1}
    assert ends == [False]
    row = job_row(backend, job)
    assert (row.status, row.enqueue_seq) == ("queued", old.enqueue_seq + 1)  # one bump
    assert queued_task(backend, job) == "generate"  # delivered under the row's seq
    assert backend.credits.balance(USER_A) == (100, 8)


def test_a_requeue_whose_enqueue_failed_is_delivered_by_a_later_pass():
    backend, c = reaper_world()
    job = start_job(c)
    old = claim(backend, c, job)
    backend.clock.advance(91)
    backend.queue.down = True
    assert reap_once(c).errors == 1
    row = job_row(backend, job)
    assert (row.status, row.enqueue_seq) == ("queued", old.enqueue_seq + 1)
    backend.queue.down = False
    backend.clock.advance(61)
    assert reap_once(c).counts == {"reenqueued": 1}
    assert job_row(backend, job).enqueue_seq == old.enqueue_seq + 2
    work(c)
    assert (job_row(backend, job).status, job_row(backend, job).attempt) == ("succeeded", 2)


def test_a_stale_row_never_requeues_a_job_claimed_again():
    """Two reapers read the same stale row; the slower one acts after the new worker claimed."""
    backend, c = reaper_world()
    job = start_job(c)
    stale = claim(backend, c, job)
    backend.clock.advance(91)
    reap_once(c)
    claim(backend, c, job_row(backend, job))
    backend.jobs.stale_running = lambda before: [stale]
    assert reap_once(c).counts == {}
    assert (job_row(backend, job).status, job_row(backend, job).attempt) == ("running", 2)


# -- R2 queued --------------------------------------------------------------------------------


def test_reap_queued_missing_from_queue(alerts):
    backend, c = reaper_world()
    job = start_job(c)
    lose_delivery(backend, job)
    backend.clock.advance(59)
    assert reap_once(c).counts == {}
    backend.clock.advance(2)
    assert reap_once(c).counts == {"reenqueued": 1}
    assert job_row(backend, job).enqueue_seq == job.enqueue_seq + 1
    assert queued_task(backend, job) == "generate" and alerts == []
    lose_delivery(backend, job)
    backend.clock.advance(61)
    assert reap_once(c).counts == {"reenqueued": 1}
    assert alerts == [("job.reenqueued_again", "warning")]
    work(c)
    assert job_row(backend, job).status == "succeeded"


def test_a_queued_job_still_in_the_queue_waits_ten_minutes():
    backend, c = reaper_world()
    job = start_job(c)
    backend.clock.advance(599)
    assert reap_once(c).counts == {}
    backend.clock.advance(2)
    assert reap_once(c).counts == {"reenqueued": 1}
    work(c)  # the old delivery is stale and does nothing
    assert (job_row(backend, job).status, job_row(backend, job).attempt) == ("succeeded", 1)


def test_reap_queued_20min_fails_refund():
    backend, c = reaper_world()
    job = start_job(c)
    backend.clock.advance(1201)
    assert reap_once(c).counts == {"queue_timeout": 1}
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("failed", "QUEUE_TIMEOUT")
    assert session_of(backend, job)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)


def test_an_answered_job_gets_its_own_20_minutes():
    """The job was created hours before the answer: its wait starts at the answer."""
    backend, c, job = paused_at_questions()
    backend.clock.advance(5 * HOUR)
    session = c.sessions.get(USER_A, job.session_id)
    asyncio.run(resume_job(c, USER_A, session, "resume", {"reply": "answers"}))
    lose_delivery(backend, job)
    backend.clock.advance(61)
    assert reap_once(c).counts == {"reenqueued": 1}
    assert queued_task(backend, job) == "resume"
    backend.clock.advance(1200)
    assert reap_once(c).counts == {"queue_timeout": 1}


def test_a_job_resumed_just_now_is_not_a_lost_delivery():
    """The resume CAS has landed, its enqueue has not: `enqueued_at` is still hours old."""
    backend, c, job = paused_at_questions()
    backend.clock.advance(5 * HOUR)
    now = backend.clock.now()
    fields = {"input": {"reply": "answers"}, "attempt": 0, "heartbeat_at": now}
    assert backend.jobs.transition(job.id, "resume", now, **fields) is not None
    assert reap_once(c).counts == {}
    backend.clock.advance(59)
    assert reap_once(c).counts == {}
    assert job_row(backend, job).enqueue_seq == job.enqueue_seq
    # The request died there: the reaper delivers the job, whose session still says awaiting.
    backend.clock.advance(2)
    assert reap_once(c).counts == {"reenqueued": 1}
    assert session_of(backend, job)["status"] == "awaiting_input"
    work(c)
    assert job_row(backend, job).status == "succeeded"
    assert session_of(backend, job)["status"] == "succeeded"
    assert backend.credits.balance(USER_A) == (92, 0)


def test_a_job_without_a_reply_never_reopens_a_paused_session():
    backend, c = reaper_world()
    job = start_job(c)
    session_of(backend, job).update(status="awaiting_input", awaiting_kind="questions")
    work(c)
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("failed", "SESSION_ENDED")


def test_queue_down_leaves_queued_jobs_until_the_timeout():
    backend, c = reaper_world()
    job = start_job(c)
    backend.queue.down = True
    backend.clock.advance(700)
    report = reap_once(c)
    assert (report.counts, report.errors) == ({}, 1)
    assert job_row(backend, job).enqueue_seq == job.enqueue_seq  # no attempt was counted
    backend.clock.advance(600)
    assert reap_once(c).counts == {"queue_timeout": 1}


# -- R4 cancelling ----------------------------------------------------------------------------


def test_reap_cancelling_2min_forces_cancelled():
    backend, c = reaper_world()
    job = start_job(c)
    claim(backend, c, job, "analysed")

    async def no_enqueue(*a, **kw):
        raise QueueUnavailable("down")

    backend.queue.enqueue = no_enqueue  # enforce_cancel never got queued
    asyncio.run(request_cancel(c, USER_A, job.id))
    for _ in range(2):  # a live worker that ignores the stop: the heartbeat stays fresh
        backend.clock.advance(60)
        backend.jobs.heartbeat(job.id, job.enqueue_seq, backend.clock.now())
        assert reap_once(c).counts == {}
    backend.clock.advance(1)
    assert reap_once(c).counts == {"cancelled": 1}
    assert job_row(backend, job).status == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)
