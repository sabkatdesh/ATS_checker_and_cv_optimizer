"""Resume endpoints use the canonical session id and only the CAS winner resumes."""

import pytest

from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import seed_job

T1 = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
REPLY = ("reply", {"user_qna": "answers"}, "questions", "resume")
OPTIONS = (
    "cover-letter-options",
    {"tone": "formal", "length": "short"},
    "cover_letter_options",
    "resume_cover_letter",
)


def _post(client, sid, route, body):
    return client.post(f"/sessions/{sid}/{route}", json=body, headers=auth_header())


def _paused(backend, kind):
    backend.sessions.seed(USER_A, T1, status="awaiting_input", awaiting_kind=kind)
    return seed_job(backend, USER_A, T1, "awaiting_input", awaiting_kind=kind)


@pytest.mark.parametrize(("route", "body", "kind", "call"), [REPLY, OPTIONS])
def test_upper_case_path_id_resumes_the_canonical_thread(client, backend, route, body, kind, call):
    _paused(backend, kind)
    r = _post(client, T1.upper(), route, body)
    assert r.status_code == 200
    resumed = [args for name, args, _ in backend.pipeline.calls if name == call]
    assert resumed and resumed[0][0] == T1
    assert backend.sessions.raw(T1)["status"] != "failed"


@pytest.mark.parametrize(("route", "body", "kind", "call"), [REPLY, OPTIONS])
def test_double_submit_resumes_once(client, backend, route, body, kind, call):
    """A second submit (another key) while the first one's resume is queued gets the same
    answer, and the job runs once."""
    job = _paused(backend, kind)
    client.auto_drain = False
    first = _post(client, T1, route, body)
    second = _post(client, T1, route, body)
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    assert first.json()["job_id"] == job.id
    assert backend.jobs.rows[job.id].enqueue_seq == job.enqueue_seq + 1  # enqueued once
    client.drain()
    assert [n for n, _, _ in backend.pipeline.calls if n == call] == [call]
    assert backend.jobs.rows[job.id].status == "succeeded"
