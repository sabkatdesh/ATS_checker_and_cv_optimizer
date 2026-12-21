"""Reaper rules R5-R6: orphan holds, split job/session states and pruning."""

import asyncio
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest

from app.ports.credits import StuckHold
from app.services.job_resume import resume_job
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import claim, ledger, start_job
from tests.integration.jobs.reaper_world import (
    HOUR,
    job_row,
    paused_at_questions,
    reap_once,
    reaper_world,
    session_of,
    work,
)
from tests.integration.jobs.runner_world import events

# -- R5 orphan holds --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "session", "progress", "options", "kept"),
    [
        ("failed", "failed", "rewrite_started", {}, 0),
        ("cancelled", "cancelled", "not_analysed", {}, 0),
        ("cancelled", "cancelled", "rewrite_started", {}, 4),
        ("expired", "expired", "analysed", {}, 2),
        ("succeeded", "succeeded", "rewrite_started", {}, 8),
        ("succeeded", "succeeded", "rewrite_started", {"cover_letter": True}, 3),
        ("succeeded", "ineligible", "analysed", {}, 2),
        ("succeeded", "failed", "rewrite_started", {}, 0),  # never delivered
    ],
)
def test_reap_orphan_held_reservation_settled_once(status, session, progress, options, kept):
    """The finisher died between the terminal writes and the settlement."""
    backend, c = reaper_world()
    job = start_job(c)
    now = backend.clock.now()
    backend.jobs.rows[job.id] = replace(
        job, status=status, refund_progress=progress, finished_at=now
    )
    session_of(backend, job).update(status=session, options=options)
    backend.clock.advance(299)
    assert reap_once(c).counts == {}
    backend.clock.advance(2)
    assert reap_once(c).counts == {"settled": 1}
    assert backend.credits.balance(USER_A) == (100 - kept, 0)
    before = ledger(backend, job)
    assert reap_once(c).counts == {}
    assert ledger(backend, job) == before


def test_an_orphan_that_keeps_coming_back_alerts(alerts):
    backend, c = reaper_world()
    job = start_job(c)
    backend.jobs.rows[job.id] = replace(job, status="failed", finished_at=backend.clock.now())
    session_of(backend, job)["status"] = "failed"
    backend.clock.advance(301)

    def down(*args):
        raise RuntimeError("no")

    real, backend.credit_ops.settle = backend.credit_ops.settle, down
    seen: set[str] = set()
    assert reap_once(c, seen).counts == {}
    assert alerts == [("credits.settle_failed", "error")]
    backend.credit_ops.settle = real
    assert reap_once(c, seen).counts == {"settled": 1}
    assert alerts[1:] == [("credits.orphan_hold_repeats", "error")]


def test_a_hold_without_a_job_is_released_with_an_alert(alerts):
    backend, c = reaper_world()
    job = start_job(c)  # its hold has a job: never touched here
    sid = str(uuid.uuid4())
    stray = backend.credit_ops.reserve(USER_A, sid, 5, "reserve:stray")
    c.ledger_audit.add(
        StuckHold(stray, None, None),
        StuckHold(job.reservation_id, job.session_id, "queued"),
    )
    backend.clock.advance(300)
    assert "released" not in reap_once(c).counts  # five minutes: its finisher may be about to
    assert backend.credits.balance(USER_A) == (100, 13) and alerts == []
    backend.clock.advance(1)
    assert reap_once(c).counts == {"released": 1}
    assert backend.credits.balance(USER_A) == (100, 8)
    assert alerts == [("credits.stray_hold_released", "error")]


# -- split job/session states -----------------------------------------------------------------


@pytest.mark.parametrize("session_status", ["queued", "running"])
def test_a_paused_job_with_a_stranded_session_is_restored(session_status):
    """A failed `unresume` restore, or a pause whose session write was lost."""
    backend, c, job = paused_at_questions()
    session = session_of(backend, job)
    gaps = session["score_breakdown"]
    session.update(status=session_status, awaiting_kind=None, score_breakdown=None)
    assert reap_once(c).counts == {}  # it may still be moving
    backend.clock.advance(91)
    assert reap_once(c).counts == {"sessions_restored": 1}
    assert (session["status"], session["awaiting_kind"]) == ("awaiting_input", "questions")
    assert session["score_breakdown"] == gaps
    row = c.sessions.get(USER_A, job.session_id)
    asyncio.run(resume_job(c, USER_A, row, "resume", {"reply": "answers"}))
    work(c)
    assert job_row(backend, job).status == "succeeded"


def test_a_paused_job_whose_session_ended_is_closed_with_a_full_refund():
    backend, c, job = paused_at_questions()
    session_of(backend, job)["status"] = "failed"
    backend.clock.advance(91)
    assert reap_once(c).counts == {"jobs_closed": 1}
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("cancelled", "SESSION_ENDED")
    assert session_of(backend, job)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)


def test_a_crash_before_that_refund_still_gives_everything_back(alerts):
    """The row says `cancelled`, but the user pressed no stop: no fee for the analysis."""
    backend, c, job = paused_at_questions()
    session_of(backend, job)["status"] = "failed"
    backend.clock.advance(91)
    real = backend.credit_ops.settle

    def crash(*args):
        raise RuntimeError("the worker died here")

    backend.credit_ops.settle = crash
    assert reap_once(c).counts == {"jobs_closed": 1}
    assert backend.credits.balance(USER_A) == (100, 8)
    backend.credit_ops.settle = real
    backend.clock.advance(301)
    assert reap_once(c).counts["settled"] == 1
    assert job_row(backend, job).error_code == "SESSION_ENDED"
    assert backend.credits.balance(USER_A) == (100, 0)


@pytest.mark.parametrize("open_status", ["queued", "running", "awaiting_input"])
@pytest.mark.parametrize(
    ("job_status", "session_status"),
    [("failed", "failed"), ("cancelled", "cancelled"), ("expired", "expired")],
)
def test_an_ended_job_mirrors_its_open_session_without_settling(
    open_status, job_status, session_status
):
    backend, c = reaper_world()
    job = start_job(c)
    now = backend.clock.now()
    backend.jobs.rows[job.id] = replace(job, status=job_status, finished_at=now)
    backend.credit_ops.settle(job.reservation_id, 0, f"settle:{job.reservation_id}")
    session_of(backend, job).update(status=open_status, awaiting_kind=None)
    before = ledger(backend, job)
    backend.clock.advance(301)
    assert reap_once(c).counts == {"sessions_closed": 1}
    assert session_of(backend, job)["status"] == session_status
    assert ledger(backend, job) == before
    assert reap_once(c).counts == {}


def test_a_success_never_written_to_the_session_costs_nothing():
    """The finisher died right after the job's success: the user has no CV to show for it."""
    backend, c = reaper_world()
    job = start_job(c)
    claim(backend, c, job, "rewrite_started")
    backend.jobs.transition(job.id, "succeed", backend.clock.now())
    backend.clock.advance(301)
    assert reap_once(c).counts == {"sessions_closed": 1, "settled": 1}
    row = job_row(backend, job)
    assert (row.status, row.error_code) == ("succeeded", "DELIVERY_LOST")
    assert session_of(backend, job)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)


# -- R6 prune ---------------------------------------------------------------------------------


def test_reap_prunes_old_events_only():
    backend, c, job = paused_at_questions()
    old = len(events(backend, job))
    backend.jobs.rows[job.id] = replace(
        job_row(backend, job), expires_at=backend.clock.now() + timedelta(days=30)
    )
    backend.clock.advance(7 * 24 * HOUR + 1)
    seq = backend.job_events.append(job.id, "progress", {})
    assert reap_once(c).counts == {"events_pruned": old}
    assert [e.seq for e in events(backend, job)] == [seq]
    assert c.pipeline.has_checkpoint(job.session_id)  # a paused run keeps its checkpoint


def test_reap_clears_old_import_results():
    backend, c = reaper_world()
    done = replace(
        start_job(c), kind="import_profile", session_id=None, reservation_id=None,
        status="succeeded", finished_at=backend.clock.now(), result={"name": "x"},
    )  # fmt: skip
    backend.jobs.rows = {done.id: done}
    backend.clock.advance(24 * HOUR)
    assert reap_once(c).counts == {}
    backend.clock.advance(1)
    assert reap_once(c).counts == {"results_cleared": 1}
    assert backend.jobs.rows[done.id].result is None


def test_reap_drops_checkpoints_of_ended_sessions():
    backend, c, job = paused_at_questions()
    now = backend.clock.now()
    backend.credit_ops.settle(job.reservation_id, 0, f"settle:{job.reservation_id}")
    backend.jobs.rows[job.id] = replace(job, status="failed", finished_at=now)
    session_of(backend, job)["status"] = "failed"  # ended, but the delete had failed
    backend.clock.advance(301)
    real = c.checkpointer.delete_thread

    def down(thread_id):
        raise RuntimeError("no")

    c.checkpointer.delete_thread = down
    assert reap_once(c).counts == {}  # a delete that failed again is not a drop
    c.checkpointer.delete_thread = real
    assert reap_once(c).counts == {"checkpoints_dropped": 1}
    assert not c.pipeline.has_checkpoint(job.session_id)
    assert reap_once(c).counts == {}
