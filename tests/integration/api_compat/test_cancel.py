"""POST /sessions/{id}/cancel: every branch, and a run that lost its session row."""

from types import SimpleNamespace

import pytest

from app.adapters.db.errors import DbUnavailable
from app.pipeline.errors import PipelineCancelled
from app.services.cancel import cancel_session
from app.services.settlement import settle_session
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import TOKEN_B, USER_A, USER_B
from tests.fakes.fake_renderers import FakePdfRenderer

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3
RESUMES = [
    ("reply", {"user_qna": "answers"}, "questions"),
    ("cover-letter-options", {"tone": "formal", "length": "short"}, "cover_letter_options"),
]


class QueuedRunner:
    """Holds submitted runs, as a thread that has not been scheduled yet."""

    def __init__(self) -> None:
        self.queued: list = []

    def submit(self, fn) -> None:
        self.queued.append(fn)

    def run_all(self) -> None:
        while self.queued:
            self.queued.pop(0)()


@pytest.fixture
def ready(backend):
    backend.master_profiles.upsert_default(
        USER_A,
        {"full_name": "Test Person", "email": "t@example.com", "education": [{"degree": "BSc"}]},
    )
    fund(backend, USER_A, 100)
    return backend


@pytest.fixture
def container(client):
    return client.app.state.container


@pytest.fixture
def queued(container):
    runner = QueuedRunner()
    container.runner.submit = runner.submit
    return runner


def _held(backend, status="running", kind=None, price=13):
    sid = backend.sessions.seed(USER_A, status=status, awaiting_kind=kind, price_credits=price)
    backend.credit_ops.reserve(USER_A, sid, price, f"reserve:{sid}")
    return sid


def _cancel(client, sid, headers=None):
    return client.post(f"/sessions/{sid}/cancel", headers=headers or auth_header())


def _start(client):
    r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    assert r.status_code == 202, r.text
    return r.json()["thread_id"]


def _ledger(backend, sid):
    """(kind, delta_balance, delta_held) of the session's ledger rows, oldest first."""
    rows = [r for r in backend.credits.ledger_rows if r.get("session_id") == sid]
    return [(r["kind"], r["delta_balance"], r["delta_held"]) for r in rows]


def _refunded(price):
    return [("reserve", 0, price), ("release", 0, -price)]


def _eligible():
    return {
        "eligible": True,
        "eligibility": SimpleNamespace(score=70),
        "tailored_cv": {"full_name": "T"},
        "domain": "tech",
    }


def test_a_live_run_is_asked_to_stop(client, ready):
    sid = _held(ready)
    ready.pipeline.cancel_result = True
    r = _cancel(client, sid)
    assert (r.status_code, r.json()) == (202, {"status": "cancelling"})
    assert ("cancel_live", (sid,), {}) in ready.pipeline.calls
    assert ready.sessions.raw(sid)["status"] == "running"  # the run ends it and settles
    assert ready.credits.balance(USER_A) == (100, 13)


def test_an_orphaned_running_session_is_failed_and_refunded(client, ready):
    """An API restart left the row running with a hold and no run behind it."""
    sid = _held(ready)
    r = _cancel(client, sid)
    assert (r.status_code, r.json()) == (200, {"status": "failed", "credits_returned": 13})
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert ready.credits.balance(USER_A) == (100, 0)
    assert _ledger(ready, sid) == _refunded(13)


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
    assert _cancel(client, sid).json() == {"status": "failed", "credits_returned": 8}
    assert _ledger(ready, sid) == _refunded(8)


@pytest.mark.parametrize(("kind", "captured"), [("questions", 2), ("cover_letter_options", 6)])
def test_a_paused_session_is_cancelled_and_keeps_the_stage_share(client, ready, kind, captured):
    sid = _held(ready, "awaiting_input", kind)
    r = _cancel(client, sid)
    assert (r.status_code, r.json()) == (
        200,
        {"status": "cancelled", "credits_returned": 13 - captured},
    )
    row = ready.sessions.raw(sid)
    assert (row["status"], row["awaiting_kind"]) == ("cancelled", None)
    assert ready.credits.balance(USER_A) == (100 - captured, 0)
    assert _ledger(ready, sid) == [
        ("reserve", 0, 13),
        ("capture", -captured, -captured),
        ("release", 0, captured - 13),
    ]
    assert ("summary", (sid,), {}) in ready.pipeline.calls  # archived with the checkpoints


def test_cancelling_twice_reports_the_state_and_moves_nothing(client, ready):
    sid = _held(ready, "awaiting_input", "questions")
    _cancel(client, sid)
    before = _ledger(ready, sid)
    r = _cancel(client, sid)
    assert (r.status_code, r.json()) == (200, {"status": "cancelled"})
    assert _ledger(ready, sid) == before


@pytest.mark.parametrize("status", ["succeeded", "failed", "ineligible", "expired"])
def test_a_finished_session_cannot_be_cancelled(client, ready, status):
    sid = ready.sessions.seed(USER_A, status=status)
    r = _cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == status


def test_a_finishing_run_is_not_taken_for_an_orphan(client, ready, container):
    """The graph has closed the run but the PDFs are still being made."""
    sid = _held(ready)
    with container.active_runs.track(sid):
        r = _cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == "running"
    assert ready.credits.balance(USER_A) == (100, 13)


def test_another_users_session_is_not_found(client, ready):
    sid = _held(ready)
    assert _cancel(client, sid, auth_header(TOKEN_B)).status_code == 404
    assert _cancel(client, "not-a-uuid").status_code == 404
    assert client.post(f"/sessions/{sid}/cancel").status_code == 401
    assert ready.sessions.raw(sid)["status"] == "running"
    assert ready.credits.balance(USER_B) == (0, 0)


def test_the_idempotency_key_replays_the_first_answer(client, ready):
    sid = _held(ready)
    headers = {**auth_header(), "Idempotency-Key": "cancel-key-0001"}
    first, second = _cancel(client, sid, headers), _cancel(client, sid, headers)
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert _ledger(ready, sid) == _refunded(13)


def test_cancel_before_the_run_starts_stops_the_run(client, ready):
    ready.pipeline.result = _eligible()
    client.auto_drain = False  # the job stays queued until drain()
    sid = _start(client)
    assert ready.sessions.raw(sid)["status"] == "queued"
    assert _cancel(client, sid).json() == {"status": "failed", "credits_returned": 8}
    assert ready.jobs.for_session(USER_A, sid).status == "cancelled"
    client.drain()
    assert [n for n, _, _ in ready.pipeline.calls if n == "run"] == []
    assert FakePdfRenderer.calls == []
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert _ledger(ready, sid) == _refunded(8)


@pytest.mark.parametrize(("route", "body", "kind"), RESUMES)
def test_cancel_before_a_resume_starts_stops_it(client, ready, queued, route, body, kind):
    sid = _held(ready, "awaiting_input", kind)
    assert client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header()).is_success
    assert _cancel(client, sid).json()["status"] == "failed"
    queued.run_all()
    assert [n for n, _, _ in ready.pipeline.calls if n.startswith("resume")] == []
    assert _ledger(ready, sid) == _refunded(13)


@pytest.mark.parametrize("ending", ["success", "ineligible", "pause", "failure", "cancelled"])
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
        return {"eligible": False} if ending == "ineligible" else _eligible()

    ready.pipeline.run = run
    sid = _start(client)
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert ready.sessions.raw(sid).get("awaiting_kind") is None
    assert FakePdfRenderer.calls == []
    assert _ledger(ready, sid) == _refunded(8)


@pytest.mark.parametrize(
    "result", [_eligible(), {"eligible": False}, _eligible() | {"tailored_cv": None}]
)
def test_a_status_lost_during_finalize_is_not_overwritten_or_charged(
    client, ready, container, result
):
    """The loser of the status write settles nothing: the hold is the winner's to settle."""
    ready.pipeline.result = result
    real_get = ready.sessions.get

    def get_then_lose(user_id, session_id):
        row = real_get(user_id, session_id)
        if ready.pipeline.calls:  # finalize has read a running row; the cancel lands now
            ready.sessions.rows[session_id]["status"] = "failed"
        return row

    ready.sessions.get = get_then_lose
    sid = _start(client)
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert _ledger(ready, sid) == [("reserve", 0, 8)]
    settle_session(container, USER_A, sid, "failed", "not_analysed")
    assert _ledger(ready, sid) == _refunded(8)


def test_completion_racing_stop_settles_once(client, ready, queued):
    """The cancel read a running row, then the run completed before it could act."""
    ready.pipeline.result = _eligible()
    sid = _start(client)

    def finish_first(thread_id):
        queued.run_all()
        return False

    ready.pipeline.cancel_live = finish_first
    r = _cancel(client, sid)
    assert (r.status_code, r.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert ready.sessions.raw(sid)["status"] == "succeeded"
    assert _ledger(ready, sid) == [("reserve", 0, 8), ("capture", -8, -8)]


def test_stop_racing_a_reply_acts_on_the_new_state(client, ready):
    sid = _held(ready, "awaiting_input", "questions")
    real = ready.sessions.transition

    def reply_wins(user_id, session_id, from_status, from_kind, to_status):
        ready.sessions.transition = real
        real(user_id, session_id, "awaiting_input", "questions", "running")
        return real(user_id, session_id, from_status, from_kind, to_status)

    ready.sessions.transition = reply_wins
    ready.pipeline.cancel_result = True
    assert _cancel(client, sid).json() == {"status": "cancelling"}
    assert _ledger(ready, sid) == [("reserve", 0, 13)]


@pytest.mark.parametrize(("route", "body", "kind"), RESUMES)
def test_a_resume_that_cannot_be_scheduled_fails_and_refunds(
    client, ready, container, route, body, kind
):
    sid = _held(ready, "awaiting_input", kind)

    def submit(fn):
        raise RuntimeError("can't start new thread")

    container.runner.submit = submit
    r = client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header())
    assert r.status_code == 500
    assert ready.sessions.raw(sid)["status"] == "failed"
    assert _ledger(ready, sid) == _refunded(13)


def test_stop_while_the_pdf_is_being_stored_is_refused(client, ready, container):
    """The graph is over and the run is finalizing: it is live, not an orphan."""
    ready.pipeline.result = _eligible()
    real_put = ready.storage.put
    seen: list = []

    def put(bucket, path, data, content_type):
        sid = path.split("/")[1]
        seen.append(cancel_session(container, USER_A, container.sessions.get(USER_A, sid)))
        real_put(bucket, path, data, content_type)

    ready.storage.put = put
    sid = _start(client)
    assert seen == [None]
    assert ready.sessions.raw(sid)["status"] == "succeeded"
    assert _ledger(ready, sid) == [("reserve", 0, 8), ("capture", -8, -8)]
