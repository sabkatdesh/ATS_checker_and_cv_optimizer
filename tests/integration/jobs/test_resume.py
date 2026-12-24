"""Answering a paused job: same job re-queued with the reply, expiry, double submits, 503."""

import asyncio
from datetime import timedelta

from app.ports.queue import QueueUnavailable
from app.services.job_cancel import request_cancel
from app.services.job_finish import finish_succeeded
from app.workers.reaper import reap
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import run_due
from tests.integration.jobs.cancel_world import client, ledger, new_world, start_job
from tests.integration.jobs.runner_world import events, script


def _paused():
    """A real run paused at the gap questions (a hold of 8)."""
    backend, c = new_world(script(questions=True))
    job = start_job(c)
    asyncio.run(run_due(c))
    assert backend.jobs.rows[job.id].status == "awaiting_input"
    return backend, c, job


def _reply(tc, job, key=None, body=None):
    headers = {**auth_header(), **({"Idempotency-Key": key} if key else {})}
    return tc.post(
        f"/sessions/{job.session_id}/reply", json=body or {"user_qna": "answers"}, headers=headers
    )


def test_resume_requeues_same_job():
    backend, c, job = _paused()
    tc = client(c)
    r = _reply(tc, job)
    assert r.status_code == 200 and r.json()["job_id"] == job.id
    row = backend.jobs.rows[job.id]
    assert (row.status, row.input, row.attempt) == ("queued", {"reply": "answers"}, 0)
    assert row.enqueue_seq == job.enqueue_seq + 1
    assert backend.sessions.raw(job.session_id)["status"] == "queued"
    assert asyncio.run(backend.queue.exists(f"{job.id}:{row.enqueue_seq}"))
    tc.drain()
    done = backend.jobs.rows[job.id]
    assert (done.status, done.input, done.attempt) == ("succeeded", None, 1)
    assert len(backend.jobs.rows) == 1  # no second job
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]  # one hold, one settle
    assert [e.type for e in events(backend, job)][-1] == "done"


def test_answers_after_expiry_409():
    """Past expires_at the answers are refused even before the reaper has expired the job."""
    backend, c, job = _paused()
    expires = backend.jobs.rows[job.id].expires_at
    assert expires is not None
    backend.clock.advance((expires - backend.clock.now()).total_seconds())
    r = _reply(client(c), job)
    assert (r.status_code, r.json()["code"]) == (409, "SESSION_NOT_AWAITING_INPUT")
    assert backend.jobs.rows[job.id].status == "awaiting_input"  # the reaper's to expire
    assert backend.credits.balance(USER_A) == (100, 8)
    backend.clock.advance(1)
    asyncio.run(reap({"c": c}))
    assert backend.jobs.rows[job.id].status == "expired"
    r = _reply(client(c), job)  # and after it, the same answer
    assert (r.status_code, r.json()["code"]) == (409, "SESSION_NOT_AWAITING_INPUT")
    assert backend.credits.balance(USER_A) == (98, 0)


def test_answers_just_before_expiry_are_taken():
    backend, c, job = _paused()
    expires = backend.jobs.rows[job.id].expires_at
    assert expires is not None
    backend.clock.advance((expires - backend.clock.now() - timedelta(seconds=1)).total_seconds())
    assert _reply(client(c), job).status_code == 200


def test_answers_after_cancel_409():
    backend, c, job = _paused()
    tc = client(c)
    assert tc.post(f"/jobs/{job.id}/cancel", headers=auth_header()).status_code == 200
    r = _reply(tc, job)
    assert (r.status_code, r.json()["code"]) == (409, "SESSION_NOT_AWAITING_INPUT")


def test_reply_twice_returns_existing():
    backend, c, job = _paused()
    tc = client(c)
    first, second = _reply(tc, job, key="reply-key-0001"), _reply(tc, job, key="reply-key-0002")
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    assert backend.jobs.rows[job.id].enqueue_seq == job.enqueue_seq + 1  # enqueued once
    tc.drain()
    assert backend.jobs.rows[job.id].status == "succeeded"
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]
    # Once the run has used the reply, another submit is a plain "not waiting".
    assert _reply(tc, job).status_code in (400, 409)


def test_reply_enqueue_unavailable_503():
    backend, c, job = _paused()
    tc = client(c)
    backend.queue.down = True
    r = _reply(tc, job)
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    row = backend.jobs.rows[job.id]
    assert (row.status, row.input) == ("awaiting_input", None)
    session = backend.sessions.raw(job.session_id)
    assert (session["status"], session["awaiting_kind"]) == ("awaiting_input", "questions")
    assert backend.credits.balance(USER_A) == (100, 8)
    backend.queue.down = False
    assert _reply(tc, job).status_code == 200  # answering again works
    tc.drain()
    assert backend.jobs.rows[job.id].status == "succeeded"


def test_enqueue_failure_after_a_claim_keeps_the_resume():
    """The enqueue reached Redis and a worker claimed the job before the error came back:
    the `unresume` CAS loses and the job stays with its worker."""
    backend, c, job = _paused()
    real = backend.queue.enqueue

    async def enqueue_then_fail(task, job_id, *, enqueue_seq, defer_s=0):
        await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)
        backend.jobs.claim(job_id, enqueue_seq, backend.clock.now())
        raise QueueUnavailable("timeout")

    backend.queue.enqueue = enqueue_then_fail  # type: ignore[method-assign]
    r = _reply(client(c), job)
    assert r.status_code == 503
    assert backend.jobs.rows[job.id].status == "running"


def _before_mark_enqueued(backend, act) -> None:
    real = backend.jobs.mark_enqueued

    def late(job_id, now):
        act(job_id, now)
        return real(job_id, now)

    backend.jobs.mark_enqueued = late


def test_a_reply_overtaken_by_the_reaper_leaves_the_live_run_alone():
    """The request stalled after its CAS; the reaper delivered the job and a worker claimed it."""
    backend, c, job = _paused()
    claimed: list = []

    def reaper_and_worker(job_id, now):
        seq = backend.jobs.reenqueue(job_id, job.enqueue_seq, now)
        claimed.append(backend.jobs.claim(job_id, seq, now))

    _before_mark_enqueued(backend, reaper_and_worker)
    r = _reply(client(c), job)
    assert (r.status_code, r.json()["job_id"]) == (200, job.id)
    row = backend.jobs.rows[job.id]
    assert row == claimed[0] and row.status == "running"  # still the run's, seq and all
    assert not asyncio.run(backend.queue.exists(f"{job.id}:{row.enqueue_seq + 1}"))
    assert asyncio.run(finish_succeeded(c, row, if_seq=row.enqueue_seq)) is True
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]


def test_a_reply_stopped_before_its_enqueue_settles_once():
    backend, c, job = _paused()
    stop = lambda job_id, now: asyncio.run(request_cancel(c, USER_A, job_id))  # noqa: E731
    _before_mark_enqueued(backend, stop)
    assert _reply(client(c), job).status_code == 200  # taken, then stopped
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)
    assert [k for k, _, _ in ledger(backend, job)].count("capture") == 1


def test_get_job_polling_view_and_events():
    backend, c, job = _paused()
    tc = client(c)
    r = tc.get(f"/jobs/{job.id}", headers=auth_header())
    assert r.status_code == 200
    body = r.json()
    row = backend.jobs.rows[job.id]
    assert body == {
        "id": job.id,
        "kind": "generate",
        "status": "awaiting_input",
        "stage": row.stage,
        "pct": body["pct"],
        "last_seq": row.event_seq,
        "refund_progress": "analysed",
        "error_code": None,
        "session_id": job.session_id,
        "refund_now": {"captured": 2, "released": 6},
    }
    assert 0 < body["pct"] < 100 and "events" not in body
    page = tc.get(f"/jobs/{job.id}?after_seq=2", headers=auth_header()).json()
    seqs = [e["seq"] for e in page["events"]]
    assert seqs == list(range(3, row.event_seq + 1))
    assert page["events"][-1]["type"] == "question"
    assert tc.get(f"/jobs/{job.id}?after_seq=-1", headers=auth_header()).status_code == 422
    assert tc.get(f"/jobs/{job.id}").status_code == 401
