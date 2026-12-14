"""Every way a generation ends leaves the ledger settled by outcome and stage."""

from contextlib import suppress
from types import SimpleNamespace

import pytest

from app.adapters.db.errors import DbConflict, DbUnavailable
from app.domain.cv.rewrite import RewrittenCV
from app.pipeline.errors import PipelineCancelled, PipelineStepFailed
from app.pipeline.state import RunOptions
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer, FakePdfRenderer

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3
CV = {"full_name": "Test Person"}


@pytest.fixture
def ready(backend):
    backend.master_profiles.upsert_default(
        USER_A,
        {"full_name": "Test Person", "email": "t@example.com", "education": [{"degree": "BSc"}]},
    )
    backend.templates.rows.append({"id": "sleek", "tier": "designed", "is_active": True})
    fund(backend, USER_A, 100)
    return backend


def _eligible(**extra):
    return {
        "eligible": True,
        "eligibility": SimpleNamespace(score=70),
        "tailored_cv": CV,
        "domain": "tech",
        **extra,
    }


def _start(client, cover_letter=False, **body):
    r = client.post(
        "/sessions/start",
        json={"job_description": JD, "cover_letter": cover_letter, **body},
        headers=start_headers(),
    )
    assert r.status_code == 202, r.text
    return r.json()["thread_id"]


def _status(client, tid):
    return client.get(f"/sessions/{tid}/status", headers=auth_header()).json()["status"]


def _captured(backend, tid):
    row = backend.credit_ops.open_reservation(USER_A, tid)
    assert row.status != "held"
    assert backend.credits.balance(USER_A) == (100 - row.captured, 0)
    return row.captured


def test_success_captures_the_full_price(client, ready):
    ready.pipeline.result = _eligible(
        cover_letter={"body": "x"},
        options=RunOptions(cover_letter=True, cover_letter_tone="formal"),
    )
    tid = _start(client, cover_letter=True)
    assert _status(client, tid) == "complete"
    assert _captured(ready, tid) == 13


def test_ineligible_captures_the_analysis_fee(client, ready):
    ready.pipeline.result = {"eligible": False}
    tid = _start(client)
    assert _status(client, tid) == "ineligible"
    assert _captured(ready, tid) == 2


@pytest.mark.parametrize("error", [PipelineStepFailed("rewrite", "INTERNAL"), RuntimeError("x")])
def test_a_failed_run_captures_nothing(client, ready, error):
    ready.pipeline.error = error
    tid = _start(client)
    assert ready.sessions.raw(tid)["status"] == "failed"
    assert _captured(ready, tid) == 0


@pytest.mark.parametrize(
    ("node", "stage", "when", "passes", "captured"),
    [
        ("eligibility", "analysis", "during", 0, 0),
        ("jd_extract", "analysis", "before", 0, 0),
        ("eligibility", "analysis", "after", 0, 2),
        ("rewrite", "rewrite", "during", 0, 6),
        ("rewrite", "rewrite", "before", 0, 2),
        ("rewrite", "rewrite", "before", 1, 6),  # looped back: a rewrite already ran
    ],
)
def test_cancel_captures_by_stage(client, ready, node, stage, when, passes, captured):
    ready.pipeline.values = {"passes": passes}
    ready.pipeline.error = None

    def cancelled(**kwargs):
        raise PipelineCancelled(node, stage, when)

    ready.pipeline.run = cancelled
    tid = _start(client, cover_letter=True)
    assert ready.sessions.raw(tid)["status"] == "cancelled"
    assert _captured(ready, tid) == captured
    # The passes are read before the checkpoints are archived and dropped.
    assert [c[0] for c in ready.pipeline.calls] == ["get_state", "summary"]


def test_cancel_with_unreadable_state_still_settles(client, ready):
    def cancelled(**kwargs):
        ready.pipeline.error = RuntimeError("state unreadable")
        raise PipelineCancelled("rewrite", "rewrite", "before")

    ready.pipeline.run = cancelled
    tid = _start(client, cover_letter=True)
    assert ready.sessions.raw(tid)["status"] == "cancelled"
    assert _captured(ready, tid) == 2


def test_render_failure_fails_the_session_and_refunds(client, ready):
    FakePdfRenderer.raise_on_render = RuntimeError("render failed")
    ready.pipeline.result = _eligible(cover_letter={"body": "x"})
    tid = _start(client, cover_letter=True)
    row = ready.sessions.raw(tid)
    assert (_status(client, tid), row["status"]) == ("error", "failed")
    assert row["tailored_cv"] == CV  # kept, so another template can re-render it
    assert row.get("current_render_id") is None
    assert FakeCoverLetterRenderer.calls == []
    assert _captured(ready, tid) == 0


def test_the_tailored_cv_is_stored_as_json(client, ready):
    ready.pipeline.result = _eligible(tailored_cv=RewrittenCV(professional_summary="new"))
    tid = _start(client)
    stored = ready.sessions.raw(tid)["tailored_cv"]
    assert isinstance(stored, dict)
    assert stored["professional_summary"] == "new"


def test_renders_the_template_that_was_priced(client, ready):
    ready.master_profiles.default[USER_A]["preferred_template"] = "classic"
    ready.pipeline.result = _eligible()
    tid = _start(client, template_id="sleek")
    assert FakePdfRenderer.calls[0][2]["template_id"] == "sleek"
    assert ready.sessions.raw(tid)["template_id"] == "sleek"
    assert _captured(ready, tid) == 10


def test_a_lost_status_write_on_success_refunds(client, ready):
    """The CV never reached the user, so the run counts as failed."""
    ready.pipeline.result = _eligible()
    real_update = ready.sessions.update_if_status

    def fail_success(user_id, session_id, expected, **fields):
        if fields.get("status") == "succeeded":
            raise RuntimeError("write lost")
        return real_update(user_id, session_id, expected, **fields)

    ready.sessions.update_if_status = fail_success
    tid = _start(client)
    assert ready.sessions.raw(tid)["status"] == "failed"
    assert _captured(ready, tid) == 0


def test_a_failed_run_is_refunded_even_if_the_status_write_fails(client, ready):
    ready.pipeline.error = RuntimeError("boom")
    ready.sessions.raise_on["update_if_status"] = RuntimeError("database down")

    def like_a_thread(fn):  # a background thread's error never reaches the request
        with suppress(RuntimeError):
            fn()

    client.app.state.container.runner.submit = like_a_thread
    tid = _start(client)
    assert _captured(ready, tid) == 0


@pytest.mark.parametrize(
    ("kind", "route", "body"),
    [
        ("questions", "reply", {"answers": {}}),
        ("cover_letter_options", "cover-letter-options", {"tone": "formal", "length": "short"}),
    ],
)
@pytest.mark.parametrize(
    ("error", "captured"),
    [(None, 13), (PipelineStepFailed("rewrite", "INTERNAL"), 0),
     (PipelineCancelled("verify_claims", "verify", "during"), 6)],
)  # fmt: skip
def test_resumed_runs_settle_too(client, ready, kind, route, body, error, captured):
    ready.pipeline.next_nodes = ["await_answers"]
    tid = _start(client, cover_letter=True)
    assert ready.credits.balance(USER_A) == (100, 13)  # a paused run keeps its hold
    ready.sessions.rows[tid].update(awaiting_kind=kind)
    ready.pipeline.next_nodes = []
    ready.pipeline.result = _eligible(cover_letter={"body": "x"})
    ready.pipeline.error = error
    r = client.post(f"/sessions/{tid}/{route}", json=body, headers=auth_header())
    assert r.status_code == 200, r.text
    assert _captured(ready, tid) == captured


def _break_storage(backend):
    backend.storage.fail_put = True


def _break_renders(backend, kind, error):
    real_add = backend.renders.add

    def add(user_id, session_id, **kwargs):
        if (kwargs["template_id"] == "cover_letter") is (kind == "cover_letter"):
            raise error
        return real_add(user_id, session_id, **kwargs)

    backend.renders.add = add


@pytest.mark.parametrize(
    "break_delivery",
    [_break_storage, lambda b: _break_renders(b, "cv", DbUnavailable())],
    ids=["upload", "renders-insert"],
)
def test_no_stored_cv_fails_the_session_and_refunds(client, ready, break_delivery):
    break_delivery(ready)
    ready.pipeline.result = _eligible(cover_letter={"body": "x"})
    tid = _start(client, cover_letter=True)
    assert ready.sessions.raw(tid)["status"] == "failed"
    assert FakeCoverLetterRenderer.calls == []
    assert _captured(ready, tid) == 0


def test_no_tailored_cv_fails_the_session_and_refunds(client, ready):
    ready.pipeline.result = _eligible(tailored_cv=None)
    tid = _start(client)
    assert ready.sessions.raw(tid)["status"] == "failed"
    assert _captured(ready, tid) == 0


def test_a_cv_render_row_conflict_is_still_a_success(client, ready):
    _break_renders(ready, "cv", DbConflict())
    ready.pipeline.result = _eligible()
    tid = _start(client)
    assert ready.sessions.raw(tid)["status"] == "succeeded"
    assert _captured(ready, tid) == 8


def _raise_on_render(backend):
    FakeCoverLetterRenderer.raise_on_render = RuntimeError("letter failed")


def _fail_letter_upload(backend):
    real_put = backend.storage.put

    def put(bucket, path, data, content_type):
        if path.endswith("cover_letter.pdf"):
            raise RuntimeError("upload failed")
        real_put(bucket, path, data, content_type)

    backend.storage.put = put


@pytest.mark.parametrize(
    ("letter", "break_delivery"),
    [
        (None, lambda b: None),
        ({"body": "x"}, _raise_on_render),
        ({"body": "x"}, _fail_letter_upload),
        ({"body": "x"}, lambda b: _break_renders(b, "cover_letter", DbUnavailable())),
    ],
    ids=["skipped", "render", "upload", "renders-insert"],
)
def test_an_undelivered_cover_letter_is_not_charged(client, ready, letter, break_delivery):
    break_delivery(ready)
    ready.pipeline.result = _eligible(cover_letter=letter)
    tid = _start(client, cover_letter=True)
    assert ready.sessions.raw(tid)["status"] == "succeeded"
    assert ready.sessions.raw(tid)["cover_letter_text"] is None  # refunded, so not handed over
    assert _captured(ready, tid) == 13 - 5


def test_a_cover_letter_render_row_conflict_counts_as_delivered(client, ready):
    _break_renders(ready, "cover_letter", DbConflict())
    ready.pipeline.result = _eligible(cover_letter={"body": "x"})
    tid = _start(client, cover_letter=True)
    assert ready.sessions.raw(tid)["cover_letter_text"] == "PLAIN COVER LETTER"
    assert _captured(ready, tid) == 13


def test_a_letter_that_was_not_paid_for_changes_nothing(client, ready):
    ready.pipeline.result = _eligible()
    tid = _start(client, cover_letter=False)
    assert _captured(ready, tid) == 8
