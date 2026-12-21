"""POST /sessions/{id}/cancel racing the run, a reply, the finalize and the queue."""

import asyncio

import pytest

from app.pipeline.errors import PipelineCancelled
from app.services.job_cancel import request_cancel
from app.services.settlement import settle_session
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.integration.api_compat.cancel.world import (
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


def outcome(backend, sid):
    """(job status, job error_code, last event type, its code) of the session's job."""
    job = job_of(backend, sid)
    last = backend.job_events.after(job.id, 0)[-1]
    return job.status, job.error_code, last.type, last.payload.get("code")


LOST_SESSION = {
    "success": ("failed", "SESSION_ENDED", "error", "SESSION_ENDED"),
    "ineligible": ("failed", "SESSION_ENDED", "error", "SESSION_ENDED"),
    # The job pauses although its session ended: the reaper heals that strand (Task 11).
    "pause": ("awaiting_input", None, "question", None),
    "failure": ("failed", "INTERNAL", "error", "INTERNAL"),
    "cancelled": ("cancelled", None, "cancelled", None),
}


@pytest.mark.parametrize("ending", list(LOST_SESSION))
def test_a_run_that_lost_its_session_does_not_overwrite_it(client, ready, container, ending):
    """Another process ended the session while the pipeline was running."""

    def run(*, thread_id, **_):
        ready.sessions.transition(USER_A, thread_id, "running", None, "failed")
        settle_session(container, USER_A, thread_id, "failed", "not_analysed")
        if ending == "failure":
            raise RuntimeError("boom")
        if ending == "cancelled":
            raise PipelineCancelled("rewrite", "rewrite", "during")
        if ending == "pause":
            ready.pipeline.next_nodes = ["await_answers"]
        return {"eligible": False} if ending == "ineligible" else eligible()

    ready.pipeline.run = run
    sid = start(client)
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert ready.sessions.raw(sid).get("awaiting_kind") is None
    assert FakePdfRenderer.calls == []
    assert ledger(ready, sid) == refunded(8)
    assert outcome(ready, sid) == LOST_SESSION[ending]  # never `done` for an undelivered run


DELIVERY_LOST = ("succeeded", "DELIVERY_LOST", "error", "DELIVERY_LOST")


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (eligible(), DELIVERY_LOST),
        ({"eligible": False}, DELIVERY_LOST),  # an ineligible result that never reached the user
        (eligible() | {"tailored_cv": None}, ("failed", "RENDER_FAILED", "error", "RENDER_FAILED")),
    ],
)
def test_a_status_lost_during_finalize_is_not_overwritten_or_charged(
    client, ready, container, result, expected
):
    """The session ended elsewhere while the run finished: its status stands, nothing is
    captured, and the job's one settlement releases the hold."""
    ready.pipeline.result = result
    real_get = ready.sessions.get

    def get_then_lose(user_id, session_id):
        row = real_get(user_id, session_id)
        if ready.pipeline.calls:  # finalize has read a running row; the cancel lands now
            ready.sessions.rows[session_id]["status"] = "failed"
        return row

    ready.sessions.get = get_then_lose
    sid = start(client)
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert ledger(ready, sid) == refunded(8)
    settle_session(container, USER_A, sid, "failed", "not_analysed")  # a second settle: no-op
    assert ledger(ready, sid) == refunded(8)
    assert outcome(ready, sid) == expected
    view = client.get(f"/jobs/{job_of(ready, sid).id}", headers=auth_header()).json()
    assert (view["status"], view["error_code"]) == expected[:2]


def test_completion_racing_stop_settles_once(client, ready):
    """The stop read a running job, then the run completed before its CAS."""
    ready.pipeline.result = eligible()
    client.auto_drain = False
    sid = start(client)
    stale = job_of(ready, sid)
    client.drain()
    assert job_of(ready, sid).status == "succeeded"
    real_get = ready.jobs.get
    reads = iter([stale])
    ready.jobs.get = lambda user_id, job_id: next(reads, None) or real_get(user_id, job_id)
    r = cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == "succeeded"
    assert ledger(ready, sid) == [("reserve", 0, 8), ("capture", -8, -8)]


def test_stop_racing_a_reply_acts_on_the_new_state(client, ready):
    """The stop read a paused job; the reply re-queued it first: the stop ends the queued job."""
    sid = held(ready, "awaiting_input", "questions")
    client.auto_drain = False
    real = ready.jobs.request_cancel

    def reply_wins(user_id, job_id, now, **kw):
        ready.jobs.request_cancel = real
        ready.jobs.transition(job_id, "resume", now, input={"reply": "answers"})
        return real(user_id, job_id, now, **kw)

    ready.jobs.request_cancel = reply_wins
    assert cancel(client, sid).json() == {"status": "cancelled", "credits_returned": 11}
    assert job_of(ready, sid).status == "cancelled"
    assert job_of(ready, sid).input is None  # an ended job never keeps the user's answers
    assert ledger(ready, sid) == kept(13, 2)


@pytest.mark.parametrize(("route", "body", "kind"), RESUMES)
def test_a_resume_that_cannot_be_queued_goes_back_to_waiting(client, ready, route, body, kind):
    sid = held(ready, "awaiting_input", kind)
    ready.queue.down = True
    r = client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header())
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    row = ready.sessions.raw(sid)
    assert (row["status"], row["awaiting_kind"]) == ("awaiting_input", kind)
    job = job_of(ready, sid)
    assert (job.status, job.input) == ("awaiting_input", None)
    assert ledger(ready, sid) == [("reserve", 0, 13)]  # still held: the user can answer again
    ready.queue.down = False
    assert client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header()).is_success
    assert job_of(ready, sid).status == "succeeded"


def test_stop_while_the_pdf_is_being_stored_lets_the_finished_run_win(client, ready, container):
    """The graph is over and the run is storing the PDF: the stop is accepted, but the run's
    success CAS still wins over `cancelling` and settles once; the later hard stop does nothing."""
    ready.pipeline.result = eligible()
    real_put = ready.storage.put
    seen: list = []

    def put(bucket, path, data, content_type):
        sid = path.split("/")[1]
        job = container.jobs.for_session(USER_A, sid)
        seen.append(asyncio.run(request_cancel(container, USER_A, job.id)).status)
        real_put(bucket, path, data, content_type)

    ready.storage.put = put
    sid = start(client)
    assert seen[0] == "cancelling"
    assert job_of(ready, sid).status == "succeeded"
    assert ready.sessions.raw(sid)["status"] == "succeeded"
    ready.clock.advance(31)
    client.drain()  # the deferred hard stop finds the job ended
    assert job_of(ready, sid).status == "succeeded"
    assert ledger(ready, sid) == [("reserve", 0, 8), ("capture", -8, -8)]
