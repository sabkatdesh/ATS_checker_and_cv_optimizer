"""JobRunner: claims, events, pauses, resumes and failures over the real graph."""

import asyncio
import uuid
from dataclasses import replace
from datetime import timedelta

from app.container import Container
from app.pipeline.hooks import NODE_STAGES, ProgressEvent
from app.pipeline.job_hooks import EventHooks
from app.pipeline.runner import JobRunner
from app.ports.jobs import JobRow
from app.ports.llm_errors import LLMOutputInvalid
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.integration.jobs.runner_world import PRICE, events, run, script, start, world


def test_runner_happy_path_events_in_order():
    backend, c = world(script())
    job = start(c)
    run(c, job)
    got = events(backend, job)
    assert [e.seq for e in got] == list(range(1, len(got) + 1))
    types = [e.type for e in got]
    assert types[0] == "stage" and types[-1] == "done" and types.count("done") == 1
    assert set(types) == {"stage", "progress", "done"}
    stages = [e.payload["stage"] for e in got if e.type == "stage"]
    assert stages == ["analysis", "questions", "rewrite", "verify", "cover_letter"]
    pcts = [e.payload["pct"] for e in got if e.type == "progress"]
    assert pcts == sorted(set(pcts)) and pcts[-1] >= 92
    row = backend.jobs.rows[job.id]
    assert (row.status, row.attempt, row.refund_progress) == ("succeeded", 1, "rewrite_started")
    assert backend.sessions.raw(job.session_id)["status"] == "succeeded"
    assert backend.credits.balance(USER_A) == (100 - PRICE, 0)  # full capture
    assert len(FakePdfRenderer.calls) == 1
    assert got[-1].payload == {"session_id": job.session_id, "job_id": job.id}


def test_runner_pauses_on_questions():
    backend, c = world(script(questions=True))
    job = start(c)
    run(c, job)
    row = backend.jobs.rows[job.id]
    assert row.status == "awaiting_input"
    assert row.expires_at == backend.clock.now() + timedelta(hours=48)
    assert row.refund_progress == "analysed"
    raw = backend.sessions.raw(job.session_id)
    assert (raw["status"], raw["awaiting_kind"]) == ("awaiting_input", "questions")
    last = events(backend, job)[-1]
    assert last.type == "question"
    assert last.payload["questions"] == [{"id": "q1", "text": "Kubernetes?", "hint": None}]
    assert backend.credits.balance(USER_A) == (100, PRICE)  # still held


def _answer(backend: FakeBackend, c: Container, job: JobRow, reply: str) -> int:
    """What the reply route does (Task 8): job and session back to queued, reply stored."""
    now = backend.clock.now()
    assert backend.jobs.transition(job.id, "resume", now, input={"reply": reply})
    assert backend.sessions.transition(
        USER_A, job.session_id, "awaiting_input", "questions", "queued"
    )
    return backend.jobs.mark_enqueued(job.id, now)


def test_resume_uses_same_job_and_reservation():
    backend, c = world(script(questions=True))
    job = start(c)
    run(c, job)
    seq = _answer(backend, c, job, "I run Kubernetes clusters")
    run(c, job, "resume", seq)
    row = backend.jobs.rows[job.id]
    assert (row.status, row.attempt, row.input) == ("succeeded", 2, None)
    assert len(backend.jobs.rows) == 1 and len(backend.credit_ops.reservations) == 1
    assert backend.sessions.raw(job.session_id)["status"] == "succeeded"
    assert backend.credits.balance(USER_A) == (100 - PRICE, 0)
    state = c.pipeline.get_state(job.session_id)
    assert state["values"] == {}  # the checkpoints are dropped at the end
    types = [e.type for e in events(backend, job)]
    assert types.count("question") == 1 and types[-1] == "done"


def test_claim_unknown_or_terminal_job_noops():
    backend, c = world(script())
    asyncio.run(JobRunner(c).run(str(uuid.uuid4()), "generate", 1))  # a ghost delivery
    job = start(c)
    run(c, job)
    before = (
        backend.jobs.rows[job.id],
        len(events(backend, job)),
        list(backend.credits.ledger_rows),
    )
    run(c, job)  # the job is terminal now
    after = (
        backend.jobs.rows[job.id],
        len(events(backend, job)),
        list(backend.credits.ledger_rows),
    )
    assert after == before


def test_stale_delivery_ignored():
    backend, c = world(script())
    job = start(c)  # enqueue_seq 1
    seq = backend.jobs.mark_enqueued(job.id, backend.clock.now())  # re-enqueued: seq 2
    run(c, job, seq=seq - 1)  # attempt 1 arrives late
    row = backend.jobs.rows[job.id]
    assert (row.status, row.attempt) == ("queued", 0)
    assert backend.sessions.raw(job.session_id)["status"] == "queued"
    run(c, job, seq=seq)
    assert backend.jobs.rows[job.id].status == "succeeded"


def test_attempt_past_the_limit_fails_and_refunds():
    backend, c = world(script())
    job = start(c)
    backend.jobs.rows[job.id] = replace(backend.jobs.rows[job.id], attempt=2)
    run(c, job)
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("failed", "MAX_ATTEMPTS")
    assert backend.credits.balance(USER_A) == (100, 0)


def test_refund_progress_high_water():
    backend, c = world(script())
    job = start(c)
    hooks = EventHooks(c, job.id)

    def ev(node: str, phase: str, pct: int) -> ProgressEvent:
        return ProgressEvent(job.session_id, node, NODE_STAGES[node][0], phase, pct)  # type: ignore[arg-type]

    async def drive() -> list[str]:
        seen = []
        for node, phase, pct in [
            ("jd_extract", "started", 10),
            ("eligibility", "finished", 25),
            ("rewrite", "started", 70),
            ("rewrite", "finished", 70),
            ("ats_score", "finished", 70),  # looped back: never lower
            ("eligibility", "started", 70),  # an out-of-order event cannot lower it either
        ]:
            hook = hooks.before_node if phase == "started" else hooks.after_node
            await hook(ev(node, phase, pct))
            seen.append(backend.jobs.rows[job.id].refund_progress)
        return seen

    assert asyncio.run(drive()) == [
        "not_analysed",
        "analysed",
        "rewrite_started",
        "rewrite_started",
        "rewrite_started",
        "rewrite_started",
    ]
    pcts = [e.payload["pct"] for e in events(backend, job) if e.type == "progress"]
    assert pcts == [10, 25, 70]


def test_pipeline_step_failed_refunds_all():
    backend, c = world(script(rewrite=[LLMOutputInvalid("bad reply with CV text")]))
    job = start(c)
    run(c, job)
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("failed", "LLM_OUTPUT_INVALID")
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert backend.credits.balance(USER_A) == (100, 0)
    last = events(backend, job)[-1]
    assert last.type == "error"
    assert last.payload == {
        "code": "LLM_OUTPUT_INVALID",
        "message_key": "error.llm_output_invalid",
        "refund": {"captured": 0, "released": PRICE},
    }
    assert "CV text" not in str([e.payload for e in events(backend, job)])


def test_unexpected_error_fails_internal_without_text():
    backend, c = world(script())
    job = start(c)
    FakePdfRenderer.raise_on_render = None

    async def boom(*args, **kwargs):
        raise RuntimeError("secret jd text")

    c.pipeline.arun = boom  # type: ignore[method-assign]
    run(c, job)
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("failed", "INTERNAL")
    assert "secret" not in str([e.payload for e in events(backend, job)])
    assert backend.credits.balance(USER_A) == (100, 0)
