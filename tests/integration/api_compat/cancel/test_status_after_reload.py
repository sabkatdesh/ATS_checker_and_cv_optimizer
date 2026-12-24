"""What a reloaded page reads back: the refund, the questions and the warnings."""

import pytest

from app.domain.credits.refund_policy import capture_amount
from app.domain.jobs.events import QuestionData, QuestionItem
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.integration.api_compat.cancel.world import cancel, held, job_of

PROGRESS = ["not_analysed", "analysed", "rewrite_started"]


def status_of(client, sid):
    r = client.get(f"/sessions/{sid}/status", headers=auth_header())
    assert r.status_code == 200, r.text
    return r.json()


def job_body(client, ready, sid):
    return client.get(f"/jobs/{job_of(ready, sid).id}", headers=auth_header()).json()


@pytest.mark.parametrize("price", [8, 10, 12, 20])
@pytest.mark.parametrize("progress", PROGRESS)
def test_refund_now_matches_actual_refund(client, ready, container, progress, price):
    if progress == "not_analysed":  # a pause is always past the analysis
        sid = held(ready, "queued", price=price)
    else:
        sid = held(ready, "awaiting_input", "questions", price=price)
        ready.jobs.set_progress(job_of(ready, sid).id, None, progress, ready.clock.now())
    quoted = job_body(client, ready, sid)["refund_now"]
    kept = capture_amount(price, "cancelled", progress, container.pricing.refunds)
    assert quoted == {"captured": kept, "released": price - kept}
    assert cancel(client, sid).json()["credits_returned"] == quoted["released"]
    assert status_of(client, sid)["refund"] == quoted  # the same after a reload
    assert job_body(client, ready, sid)["refund_now"] is None  # the job has ended


def test_a_running_session_has_no_refund_yet(client, ready):
    body = status_of(client, held(ready))
    assert (body["refund"], body["questions"], body["expires_at"]) == (None, [], None)
    assert (body["warnings"], body["open_claims"]) == ([], 0)


def test_questions_have_ids_and_expiry_after_reload(client, ready):
    sid = held(ready, "awaiting_input", "questions")
    job = job_of(ready, sid)
    asked = QuestionData(
        questions=[QuestionItem(id="q1", text="Kubernetes?", hint="Any use counts")],
        expires_at="2030-01-01T00:00:00+00:00",
    )
    ready.job_events.append(job.id, "question", asked.model_dump())
    body = status_of(client, sid)
    assert body["questions"] == [{"id": "q1", "text": "Kubernetes?", "hint": "Any use counts"}]
    assert body["expires_at"] == asked.expires_at


def test_title_company_and_warnings_are_read_back(client, ready):
    sid = ready.sessions.seed(USER_A, status="succeeded")
    ready.sessions.update(
        USER_A,
        sid,
        jd_title="Engineer",
        jd_company="Acme",
        open_claims=2,
        pipeline_summary={"warnings": ["CLASSIC_FALLBACK"]},
    )
    body = status_of(client, sid)
    assert (body["title"], body["company"]) == ("Engineer", "Acme")
    assert (body["warnings"], body["open_claims"]) == (["CLASSIC_FALLBACK"], 2)


def test_second_cancel_returns_200_and_settles_once(client, ready):
    sid = held(ready, "awaiting_input", "questions")
    assert cancel(client, sid).status_code == 200
    assert cancel(client, sid).status_code == 200
    releases = [r for r in ready.credits.ledger_rows if r["kind"] == "release"]
    assert len(releases) == 1
