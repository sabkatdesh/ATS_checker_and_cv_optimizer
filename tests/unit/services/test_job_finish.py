"""job_finish: the jobs CAS picks one finisher, and only that one mirrors, settles and emits."""

import asyncio
import uuid
from collections.abc import Callable
from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.config.settings import AppSettings
from app.container import Container
from app.domain.jobs.events import QuestionItem
from app.ports.jobs import JobRow
from app.services import job_finish
from app.services.finalize import SessionFinish
from tests.fakes.backend import FakeBackend, fund
from tests.fakes.fake_auth import USER_A
from tests.fakes.frozen_clock import FrozenClock

PRICE = 8


def _setup(
    status: str = "running", session_status: str = "running", progress: str = "not_analysed"
) -> tuple[FakeBackend, Container, JobRow, list[str]]:
    backend = FakeBackend(clock=FrozenClock())
    fund(backend, USER_A, 100)
    sid = backend.sessions.seed(USER_A, status=session_status, price_credits=PRICE)
    res = backend.credit_ops.reserve(USER_A, sid, PRICE, f"reserve:{sid}")
    job = JobRow(
        id=str(uuid.uuid4()),
        session_id=sid,
        user_id=USER_A,
        kind="generate",
        status=status,
        reservation_id=res,
        refund_progress=progress,
    )
    backend.jobs.insert(None, job)
    settles: list[str] = []
    real = backend.credit_ops.settle

    def spy(reservation_id: str, capture: int, idem: str) -> None:
        real(reservation_id, capture, idem)
        settles.append(reservation_id)

    backend.credit_ops.settle = spy  # type: ignore[method-assign]
    c = Container(AppSettings(_env_file=None, env="test"), **backend.repos())
    return backend, c, job, settles


def _events(backend: FakeBackend, job: JobRow) -> list[tuple[str, dict]]:
    return [(e.type, e.payload) for e in backend.job_events.after(job.id, 0)]


def test_finish_only_winner_settles():
    backend, c, job, settles = _setup()
    assert asyncio.run(job_finish.finish_succeeded(c, job)) is True
    assert asyncio.run(job_finish.finish_failed(c, job, "INTERNAL")) is False
    assert asyncio.run(job_finish.finish_cancelled(c, job)) is False
    assert backend.jobs.rows[job.id].status == "succeeded"
    assert backend.sessions.raw(job.session_id)["status"] == "succeeded"
    assert len(settles) == 1
    assert backend.credits.balance(USER_A) == (100 - PRICE, 0)
    assert _events(backend, job) == [("done", {"session_id": job.session_id, "job_id": job.id})]


def test_failed_refunds_everything_and_reports_the_code():
    backend, c, job, settles = _setup(progress="rewrite_started")
    assert asyncio.run(job_finish.finish_failed(c, job, "LLM_UNAVAILABLE")) is True
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("failed", "LLM_UNAVAILABLE")
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)
    refund = {"captured": 0, "released": PRICE}
    assert _events(backend, job) == [
        (
            "error",
            {"code": "LLM_UNAVAILABLE", "message_key": "error.llm_unavailable", "refund": refund},
        )
    ]


def test_cancel_keeps_the_share_for_the_work_done():
    backend, c, job, _ = _setup(status="cancelling", progress="analysed")
    assert asyncio.run(job_finish.finish_cancelled(c, job)) is True
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)
    assert _events(backend, job) == [("cancelled", {"refund": {"captured": 2, "released": 6}})]


def test_cancel_of_a_running_job_goes_through_cancelling():
    backend, c, job, _ = _setup(progress="not_analysed")
    assert asyncio.run(job_finish.finish_cancelled(c, job)) is True
    row = backend.jobs.rows[job.id]
    assert row.status == "cancelled" and row.cancel_requested_at == backend.clock.now()
    assert backend.credits.balance(USER_A) == (100, 0)


@pytest.mark.parametrize(
    ("status", "session_status", "progress", "captured"),
    [("queued", "queued", "not_analysed", 0), ("awaiting_input", "awaiting_input", "analysed", 2)],
)
def test_cancel_of_a_queued_or_paused_job_settles_once(status, session_status, progress, captured):
    backend, c, job, settles = _setup(status, session_status, progress)
    assert asyncio.run(job_finish.finish_cancelled(c, job)) is True
    assert asyncio.run(job_finish.finish_cancelled(c, job)) is False
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert len(settles) == 1
    assert backend.credits.balance(USER_A) == (100 - captured, 0)
    refund = {"captured": captured, "released": PRICE - captured}
    assert _events(backend, job) == [("cancelled", {"refund": refund})]


def test_expired_keeps_the_analysis_fee():
    backend, c, job, _ = _setup(
        status="awaiting_input", session_status="awaiting_input", progress="analysed"
    )
    assert asyncio.run(job_finish.finish_expired(c, job)) is True
    assert backend.jobs.rows[job.id].status == "expired"
    assert backend.sessions.raw(job.session_id)["status"] == "expired"
    assert backend.credits.balance(USER_A) == (98, 0)
    (event,) = _events(backend, job)
    assert event[0] == "error" and event[1]["code"] == "EXPIRED"


def test_pause_sets_expiry_and_emits_the_questions():
    backend, c, job, settles = _setup()
    questions = [QuestionItem(id="q1", text="Kubernetes?")]
    fields = {"jd_domain": "tech"}
    assert asyncio.run(job_finish.pause(c, job, "questions", questions, fields)) is True
    row = backend.jobs.rows[job.id]
    expires = backend.clock.now() + timedelta(hours=48)
    assert (row.status, row.expires_at) == ("awaiting_input", expires)
    raw = backend.sessions.raw(job.session_id)
    assert (raw["status"], raw["awaiting_kind"], raw["jd_domain"]) == (
        "awaiting_input",
        "questions",
        "tech",
    )
    assert settles == []
    assert _events(backend, job) == [
        (
            "question",
            {
                "questions": [{"id": "q1", "text": "Kubernetes?", "hint": None}],
                "expires_at": expires.isoformat(),
            },
        )
    ]
    assert asyncio.run(job_finish.pause(c, job, "questions", questions)) is False


_FINISHERS: dict[str, Callable[[Container, JobRow], object]] = {
    "succeed": lambda c, job: job_finish.finish_succeeded(c, job),
    "fail": lambda c, job: job_finish.finish_failed(c, job, "INTERNAL"),
    "cancel": lambda c, job: job_finish.finish_cancelled(c, job),
}
_TERMINAL = {"succeed": "succeeded", "fail": "failed", "cancel": "cancelled"}
# Balance after the winner settles a hold of 8 at `analysed`: full capture, none, the fee.
_BALANCE_AFTER = {"succeed": 100 - PRICE, "fail": 100, "cancel": 98}


@settings(max_examples=40, deadline=None)
@given(
    order=st.permutations(["succeed", "fail", "cancel", "succeed", "cancel"]),
    start=st.sampled_from(["running", "cancelling", "queued", "awaiting_input"]),
)
def test_racing_finishers_settle_exactly_once(order: list[str], start: str):
    session_status = start if start in ("queued", "awaiting_input") else "running"
    backend, c, job, settles = _setup(start, session_status, progress="analysed")

    async def race() -> list[object]:
        return await asyncio.gather(*(_FINISHERS[name](c, job) for name in order))  # type: ignore[misc]

    won = asyncio.run(race())
    assert won.count(True) == 1
    winner = order[won.index(True)]
    row = backend.jobs.rows[job.id]
    assert row.status == _TERMINAL[winner]
    assert backend.sessions.raw(job.session_id)["status"] == _TERMINAL[winner]
    assert len(settles) == 1
    assert backend.credits.balance(USER_A) == (_BALANCE_AFTER[winner], 0)
    terminal_events = [t for t, _ in _events(backend, job) if t in ("done", "error", "cancelled")]
    assert len(terminal_events) == 1


@pytest.mark.parametrize(
    ("status", "outcome"), [("succeeded", "succeeded"), ("ineligible", "ineligible")]
)
def test_a_success_whose_session_already_ended_is_reported_lost(status, outcome):
    """Delivery is decided by the session write, not by the captured amount."""
    backend, c, job, settles = _setup(progress="rewrite_started")
    backend.sessions.raw(job.session_id)["status"] = "failed"  # ended by someone else
    finish = SessionFinish(status, outcome, "rewrite_started")
    assert asyncio.run(job_finish.finish_succeeded(c, job, finish)) is True
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("succeeded", "DELIVERY_LOST")
    last = _events(backend, job)[-1]
    assert (last[0], last[1]["code"]) == ("error", "DELIVERY_LOST")
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0) and len(settles) == 1


def test_a_delivered_success_emits_done_and_no_code():
    backend, c, job, _ = _setup()
    assert asyncio.run(job_finish.finish_succeeded(c, job)) is True
    assert backend.jobs.rows[job.id].error_code is None
    assert _events(backend, job)[-1][0] == "done"
