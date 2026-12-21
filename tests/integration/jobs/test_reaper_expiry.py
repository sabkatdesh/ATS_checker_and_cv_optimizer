"""Reaper rule R3: unanswered questions expire, unanswered letter options drop the letter."""

import asyncio
import threading

import pytest

from app.domain.jobs.errors import SessionNotAwaitingInput
from app.services.job_resume import resume_job
from app.workers.reaper import reap
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import claim, client, ledger
from tests.integration.jobs.reaper_world import (
    HOUR,
    job_row,
    paused_at_letter,
    paused_at_questions,
    queued_task,
    reap_once,
    session_of,
    work,
)
from tests.integration.jobs.runner_world import events


def test_gap_expiry_48h_captures_two():
    backend, c, job = paused_at_questions()
    backend.clock.advance(48 * HOUR - 60)
    assert reap_once(c).counts == {}
    assert job_row(backend, job).status == "awaiting_input"
    assert backend.credits.balance(USER_A) == (100, 8)
    backend.clock.advance(61)
    assert reap_once(c).counts == {"expired": 1}
    assert job_row(backend, job).status == "expired"
    assert session_of(backend, job)["status"] == "expired"
    assert backend.credits.balance(USER_A) == (98, 0)
    assert events(backend, job)[-1].payload["refund"] == {"captured": 2, "released": 6}


def test_cover_letter_pause_expiry_finishes_cv_minus_five():
    backend, c, job = paused_at_letter()
    backend.clock.advance(48 * HOUR + 1)
    assert reap_once(c).counts == {"letter_declined": 1}
    assert job_row(backend, job).status == "queued"
    assert session_of(backend, job)["status"] == "queued"
    assert queued_task(backend, job) == "resume_cover_letter"
    r = client(c).post(  # too late: the letter was already declined
        f"/sessions/{job.session_id}/cover-letter-options",
        json={"tone": "formal", "length": "short"},
        headers=auth_header(),
    )
    assert (r.status_code, r.json()["code"]) == (409, "SESSION_NOT_AWAITING_INPUT")
    work(c)
    assert job_row(backend, job).status == "succeeded"
    session = session_of(backend, job)
    assert session["status"] == "succeeded" and session["current_render_id"]
    assert session["cover_letter_text"] is None
    assert backend.credits.balance(USER_A) == (92, 0)  # 13 - 5
    assert events(backend, job)[-1].type == "done"


def test_a_stale_declined_run_still_declines_when_requeued():
    backend, c, job = paused_at_letter()
    backend.clock.advance(48 * HOUR + 1)
    reap_once(c)
    claim(backend, c, job_row(backend, job), "rewrite_started")
    backend.clock.advance(91)
    assert reap_once(c).counts == {"requeued": 1}
    assert queued_task(backend, job) == "resume_cover_letter"
    work(c)
    assert backend.credits.balance(USER_A) == (92, 0)


def test_letter_expiry_with_the_queue_down_is_retried():
    backend, c, job = paused_at_letter()
    backend.clock.advance(48 * HOUR + 1)
    backend.queue.down = True
    assert reap_once(c).errors == 1
    assert job_row(backend, job).status == "awaiting_input"
    assert session_of(backend, job)["awaiting_kind"] == "cover_letter_options"
    backend.queue.down = False
    assert reap_once(c).counts == {"letter_declined": 1}


def test_a_declined_letter_whose_checkpoint_is_gone_costs_nothing():
    backend, c, job = paused_at_letter()
    backend.clock.advance(48 * HOUR + 1)
    assert reap_once(c).counts == {"letter_declined": 1}
    c.checkpointer.delete_thread(job.session_id)
    work(c)
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("failed", "CHECKPOINT_LOST")
    assert session_of(backend, job)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)
    assert events(backend, job)[-1].payload["refund"] == {"captured": 0, "released": 13}


@pytest.mark.parametrize(
    ("first", "second", "status"), [("resume", "expire", "queued"), ("expire", "resume", "expired")]
)
def test_either_side_can_win_the_race_at_the_deadline(first, second, status):
    """Both have read the job as awaiting_input; the compare-and-sets land in a fixed order."""
    backend, c, job = paused_at_questions()
    backend.clock.advance(48 * HOUR - 1)
    row = job_row(backend, job)
    backend.jobs.awaiting_expired = lambda now: [row]
    session = c.sessions.get(USER_A, job.session_id)
    real, landed, tried = backend.jobs.transition, threading.Event(), []

    def ordered(job_id, event, now, **kw):
        if event == second:
            assert landed.wait(10)
        result = real(job_id, event, now, **kw)
        tried.append((event, result is not None))
        if event == first:
            landed.set()
        return result

    async def main():
        read = asyncio.Event()

        async def reply():
            task = asyncio.create_task(
                resume_job(c, USER_A, session, "resume", {"reply": "answers"})
            )
            await asyncio.sleep(0.1)  # it has read the job and waits for (or won) its turn
            read.set()
            return await task

        async def reaper():
            await read.wait()
            return await reap({"c": c, "reaper_seen": set()})

        return await asyncio.gather(reply(), reaper(), return_exceptions=True)

    backend.jobs.transition = ordered
    replied, reaped = asyncio.run(main())
    assert tried == [(first, True), (second, False)]
    assert job_row(backend, job).status == session_of(backend, job)["status"] == status
    if status == "queued":
        assert (replied.job_id, reaped.counts) == (job.id, {})
        assert backend.credits.balance(USER_A) == (100, 8)
    else:
        assert isinstance(replied, SessionNotAwaitingInput)
        assert reaped.counts == {"expired": 1}
        assert backend.credits.balance(USER_A) == (98, 0)


@pytest.mark.parametrize("skew", [-1, 1])
def test_answers_vs_expiry_race(skew):
    """Either side of the deadline the reply and the reaper race on one compare-and-set."""
    backend, c, job = paused_at_questions()
    backend.clock.advance(48 * HOUR + skew)
    if skew < 0:  # the reaper's clock is ahead: it lists the job while the answer is still valid
        row = job_row(backend, job)
        backend.jobs.awaiting_expired = lambda now: [row]
    session = c.sessions.get(USER_A, job.session_id)

    async def main():
        reply = resume_job(c, USER_A, session, "resume", {"reply": "answers"})
        ctx = {"c": c, "reaper_seen": set()}
        return await asyncio.gather(reply, reap(ctx), return_exceptions=True)

    asyncio.run(main())
    status = job_row(backend, job).status
    settles = [k for k, _, _ in ledger(backend, job) if k == "capture"]
    assert status in (("queued", "expired") if skew < 0 else ("expired",))
    assert session_of(backend, job)["status"] == status
    assert len(settles) == (1 if status == "expired" else 0)
    assert backend.credits.balance(USER_A) == ((98, 0) if status == "expired" else (100, 8))
