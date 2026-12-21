"""POST /sessions/{id}/cancel: the legacy URL of the job cancel, every branch."""

import asyncio

import pytest

from app.adapters.db.errors import DbUnavailable
from tests.fakes.backend import auth_header, start_headers
from tests.fakes.fake_auth import TOKEN_B, USER_A, USER_B
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.fakes.job_worker import seed_job
from tests.integration.api_compat.cancel.world import (
    FINISHED,
    JD,
    RESUMES,
    cancel,
    eligible,
    held,
    job_of,
    kept,
    ledger,
    refunded,
    start,
)


def test_a_live_run_is_asked_to_stop(client, ready, container):
    sid = held(ready)
    client.auto_drain = False
    r = cancel(client, sid)
    assert (r.status_code, r.json()) == (202, {"status": "cancelling"})
    job = job_of(ready, sid)
    assert job.status == "cancelling" and job.cancel_requested_at is not None
    assert asyncio.run(container.bus.is_cancelled(job.id)) is True
    assert asyncio.run(ready.queue.exists(f"cancel:{job.id}:1"))  # the hard stop is queued
    assert [e.type for e in ready.job_events.after(job.id, 0)] == ["cancelling"]
    assert ready.sessions.raw(sid)["status"] == "running"  # the worker ends it and settles
    assert ready.credits.balance(USER_A) == (100, 13)


def test_a_running_job_whose_worker_died_is_cancelled_andrefunded(client, ready):
    """Its worker is gone: the deferred hard stop finds a stale heartbeat and ends it."""
    sid = held(ready)
    client.auto_drain = False
    assert cancel(client, sid).status_code == 202
    ready.clock.advance(91)  # past the grace and the stale-heartbeat window
    client.drain()
    assert job_of(ready, sid).status == "cancelled"
    assert ready.sessions.raw(sid)["status"] == "cancelled"
    assert ready.credits.balance(USER_A) == (100, 0)
    assert ledger(ready, sid) == refunded(13)


def test_a_start_that_lost_its_commit_reply_can_be_cancelled(client, ready):
    real_start = ready.generation_start.start

    def commit_then_disconnect(*args, **kwargs):
        real_start(*args, **kwargs)
        raise DbUnavailable

    ready.generation_start.start = commit_then_disconnect
    r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    assert r.status_code == 503
    (sid,) = ready.sessions.rows
    assert ready.credits.balance(USER_A) == (100, 8)
    assert cancel(client, sid).json() == {"status": "cancelled", "credits_returned": 8}
    assert job_of(ready, sid).status == "cancelled"
    assert ledger(ready, sid) == refunded(8)


@pytest.mark.parametrize(("kind", "captured"), [("questions", 2), ("cover_letter_options", 6)])
def test_a_paused_session_is_cancelled_and_keeps_the_stage_share(client, ready, kind, captured):
    sid = held(ready, "awaiting_input", kind)
    r = cancel(client, sid)
    assert (r.status_code, r.json()) == (
        200,
        {"status": "cancelled", "credits_returned": 13 - captured},
    )
    row = ready.sessions.raw(sid)
    assert (row["status"], row["awaiting_kind"]) == ("cancelled", None)
    assert job_of(ready, sid).status == "cancelled"
    assert ready.credits.balance(USER_A) == (100 - captured, 0)
    assert ledger(ready, sid) == kept(13, captured)
    assert ("summary", (sid,), {}) in ready.pipeline.calls  # archived with the checkpoints


def test_cancelling_twice_reports_the_state_and_moves_nothing(client, ready):
    sid = held(ready, "awaiting_input", "questions")
    cancel(client, sid)
    before = ledger(ready, sid)
    r = cancel(client, sid)
    assert (r.status_code, r.json()) == (200, {"status": "cancelled"})
    assert ledger(ready, sid) == before


def test_a_second_stop_of_a_stopping_run_is_200_and_queues_nothing_new(client, ready):
    sid = held(ready)
    client.auto_drain = False
    assert cancel(client, sid).status_code == 202
    r = cancel(client, sid)
    assert (r.status_code, r.json()) == (200, {"status": "cancelling"})
    job = job_of(ready, sid)
    assert [e.type for e in ready.job_events.after(job.id, 0)] == ["cancelling"]
    assert ready.credits.balance(USER_A) == (100, 13)


@pytest.mark.parametrize(("status", "job_status"), FINISHED)
def test_a_finished_session_cannot_be_cancelled(client, ready, status, job_status):
    sid = ready.sessions.seed(USER_A, status=status)
    seed_job(ready, USER_A, sid, job_status)
    r = cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == status
    assert job_of(ready, sid).status == job_status


def test_a_session_without_a_job_cannot_be_cancelled(client, ready):
    sid = ready.sessions.seed(USER_A, status="running")
    r = cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == "running"


def test_a_live_worker_that_ignores_the_stop_is_left_for_the_reaper(client, ready):
    """The hard stop finds no delivery to abort and a fresh heartbeat: it does not guess."""
    sid = held(ready)
    client.auto_drain = False
    assert cancel(client, sid).status_code == 202
    ready.clock.advance(30)
    job = job_of(ready, sid)
    assert ready.jobs.heartbeat(job.id, job.enqueue_seq, ready.clock.now())
    client.drain()
    assert job_of(ready, sid).status == "cancelling"
    assert ready.sessions.raw(sid)["status"] == "running"
    assert ready.credits.balance(USER_A) == (100, 13)


def test_another_users_session_is_not_found(client, ready):
    sid = held(ready)
    assert cancel(client, sid, auth_header(TOKEN_B)).status_code == 404
    assert cancel(client, "not-a-uuid").status_code == 404
    assert client.post(f"/sessions/{sid}/cancel").status_code == 401
    assert ready.sessions.raw(sid)["status"] == "running"
    assert job_of(ready, sid).status == "running"
    assert ready.credits.balance(USER_B) == (0, 0)


def test_the_idempotency_key_replays_the_first_answer(client, ready):
    sid = held(ready, "queued")
    headers = {**auth_header(), "Idempotency-Key": "cancel-key-0001"}
    first, second = cancel(client, sid, headers), cancel(client, sid, headers)
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert first.json() == {"status": "cancelled", "credits_returned": 13}
    assert ledger(ready, sid) == refunded(13)


def test_cancel_before_the_run_starts_stops_the_run(client, ready):
    ready.pipeline.result = eligible()
    client.auto_drain = False  # the job stays queued until drain()
    sid = start(client)
    assert ready.sessions.raw(sid)["status"] == "queued"
    assert cancel(client, sid).json() == {"status": "cancelled", "credits_returned": 8}
    assert job_of(ready, sid).status == "cancelled"
    client.drain()
    assert [n for n, _, _ in ready.pipeline.calls if n == "run"] == []
    assert FakePdfRenderer.calls == []
    assert ready.sessions.raw(sid)["status"] == "cancelled"
    assert ledger(ready, sid) == refunded(8)


@pytest.mark.parametrize(("route", "body", "kind"), RESUMES)
def test_cancel_before_a_resume_starts_stops_it(client, ready, route, body, kind):
    """The resumed job is queued again: the stop ends it before a worker claims it, and keeps
    the share of the work already done (as a stop while paused would)."""
    sid = held(ready, "awaiting_input", kind)
    client.auto_drain = False
    assert client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header()).is_success
    assert job_of(ready, sid).status == "queued"
    captured = 2 if kind == "questions" else 6
    assert cancel(client, sid).json() == {"status": "cancelled", "credits_returned": 13 - captured}
    client.drain()
    assert [n for n, _, _ in ready.pipeline.calls if n.startswith("resume")] == []
    assert ready.sessions.raw(sid)["status"] == "cancelled"
    assert ledger(ready, sid) == kept(13, captured)
