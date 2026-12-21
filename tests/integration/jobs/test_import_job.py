"""Profile import as a job: 202 + job, the result once, free, stoppable, the CV text not kept."""

import asyncio
import uuid
from datetime import timedelta

import pytest

from app.adapters.db.errors import DbUnavailable
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.jobs.errors import CreationRateLimited
from app.ports.jobs import JobRow
from app.ports.llm_errors import LLMRefused
from app.ports.queue import QueueUnavailable
from app.services.job_cancel import request_cancel
from app.services.job_import import start_import
from app.workers.reaper import reap
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A
from tests.fakes.job_worker import run_due
from tests.integration.jobs.cancel_world import client, new_world
from tests.pipeline.scripted_gateway import Hang

CV = "Jane Canary, backend engineer with a strong record of delivery. " * 4
PROFILE = UniversalCVStructured(domain="tech", professional_summary="Backend engineer.")


def _post(tc, key: str | None = None, text: str = CV):
    headers = auth_header() | ({"Idempotency-Key": key} if key else {})
    return tc.post("/profile/import-cv", json={"cv_text": text}, headers=headers)


def _result(tc, job_id: str, headers=None):
    return tc.get(f"/profile/import/{job_id}/result", headers=headers or auth_header())


def _types(backend, job_id: str) -> list[str]:
    return [e.type for e in backend.job_events.after(job_id, 0)]


def test_import_returns_202_and_result_once():
    backend, c = new_world()
    backend.llm.push("profile_import", PROFILE)
    tc = client(c)
    r = _post(tc)
    assert r.status_code == 202 and set(r.json()) == {"job_id"}
    job_id = r.json()["job_id"]
    assert backend.llm.requests == []  # the request never waits on the LLM
    waiting = _result(tc, job_id)
    assert (waiting.status_code, waiting.json()) == (202, {"status": "queued"})

    tc.drain()
    assert _types(backend, job_id) == ["done"]
    assert _result(tc, job_id, auth_header(TOKEN_B)).status_code == 404  # and takes nothing
    first = _result(tc, job_id)
    assert first.status_code == 200
    assert first.json() == {"profile": PROFILE.model_dump(mode="json")}
    second = _result(tc, job_id)
    assert (second.status_code, second.json()["code"]) == (410, "IMPORT_RESULT_GONE")
    assert backend.jobs.rows[job_id].result is None


def test_result_of_an_unknown_or_other_kind_of_job_is_404():
    backend, c = new_world()
    generate = JobRow(str(uuid.uuid4()), str(uuid.uuid4()), USER_A, "generate", "succeeded")
    backend.jobs.insert(None, generate)
    tc = client(c)
    for job_id in (generate.id, str(uuid.uuid4()), "not-a-uuid"):
        r = _result(tc, job_id)
        assert (r.status_code, r.json()["code"]) == (404, "JOB_NOT_FOUND")
    assert tc.get(f"/profile/import/{generate.id}/result").status_code == 401


def test_the_route_stops_a_running_import():
    backend, c = new_world()
    tc = client(c)
    job_id = _post(tc).json()["job_id"]
    backend.queue._entries[f"{job_id}:1"].state = "done"  # noqa: SLF001 - a worker took it
    assert backend.jobs.claim(job_id, 1, backend.clock.now()) is not None

    r = tc.post(f"/jobs/{job_id}/cancel", headers=auth_header())
    assert r.status_code == 202
    assert (r.json()["status"], r.json()["refund"]) == ("cancelling", None)
    row = backend.jobs.rows[job_id]
    assert (row.status, row.cancel_requested_at) == ("cancelling", backend.clock.now())
    assert asyncio.run(c.bus.is_cancelled(job_id))
    assert _types(backend, job_id) == ["cancelling"]
    stop = backend.queue._entries[f"cancel:{job_id}:1"]  # noqa: SLF001 - test world
    assert (stop.task, stop.state) == ("enforce_cancel", "queued")


def test_import_makes_no_reservation():
    backend, c = new_world()
    backend.llm.push("profile_import", PROFILE)
    before, ledger = backend.credits.balance(USER_A), list(backend.credits.ledger_rows)
    tc = client(c, auto_drain=True)
    job = backend.jobs.rows[_post(tc).json()["job_id"]]
    assert (job.kind, job.status) == ("import_profile", "succeeded")
    assert (job.session_id, job.reservation_id) == (None, None)
    assert backend.credit_ops.reservations == {}
    assert backend.credits.balance(USER_A) == before
    assert backend.credits.ledger_rows == ledger


def test_import_input_cleared_after_run():
    backend, c = new_world()
    backend.llm.push("profile_import", PROFILE, LLMRefused("refused"))
    tc = client(c)
    for status in ("succeeded", "failed"):
        job_id = _post(tc).json()["job_id"]
        assert backend.jobs.rows[job_id].input == {"cv_text": CV.strip()}
        (entry,) = [e for e in backend.queue._entries.values() if e.job_id == job_id]  # noqa: SLF001
        assert "Canary" not in repr(entry)  # the payload is ids only
        tc.drain()
        job = backend.jobs.rows[job_id]
        assert (job.status, job.input) == (status, None)


def test_import_cancel_stops_llm():
    backend, c = new_world()
    backend.llm.push("profile_import", Hang(30))
    ledger = list(backend.credits.ledger_rows)

    async def main() -> JobRow:
        job_id = await start_import(c, USER_A, CV, None)
        worker = asyncio.create_task(run_due(c))
        while not backend.llm.requests:
            await asyncio.sleep(0.01)
        reply = await request_cancel(c, USER_A, job_id)
        assert (reply.status, reply.refund, reply.accepted) == ("cancelling", None, True)
        await asyncio.wait_for(worker, 5)  # far below the 30s hang
        return backend.jobs.rows[job_id]

    job = asyncio.run(main())
    assert backend.llm.cancel_tokens[0].is_cancelled
    assert (job.status, job.input, job.result) == ("cancelled", None, None)
    assert _types(backend, job.id) == ["cancelling", "cancelled"]
    assert backend.credits.ledger_rows == ledger
    r = _result(client(c), job.id)
    assert (r.status_code, r.json()["code"]) == (409, "IMPORT_CANCELLED")


def test_cancel_of_a_queued_import_drops_the_text():
    backend, c = new_world()
    tc = client(c)
    job_id = _post(tc).json()["job_id"]
    r = tc.post(f"/jobs/{job_id}/cancel", headers=auth_header())
    assert (r.status_code, r.json()["status"], r.json()["refund"]) == (200, "cancelled", None)
    tc.drain()
    assert backend.jobs.rows[job_id].input is None
    assert backend.llm.requests == []


@pytest.mark.parametrize(
    ("error", "code"), [(LLMRefused("Canary"), "CONTENT_REFUSED"), (RuntimeError, "INTERNAL")]
)
def test_import_failure_emits_the_code_only(error, code, capfd):
    backend, c = new_world()
    if error is not RuntimeError:  # an unscripted step raises a plain AssertionError
        backend.llm.push("profile_import", error)
    tc = client(c, auto_drain=True)
    job_id = _post(tc).json()["job_id"]
    (event,) = backend.job_events.after(job_id, 0)
    assert event.type == "error"
    assert event.payload == {"code": code, "message_key": f"error.{code.lower()}", "refund": None}
    assert backend.jobs.rows[job_id].error_code == code
    assert "Canary" not in capfd.readouterr().out


def test_an_internal_failure_reads_as_unavailable():
    _, c = new_world()
    tc = client(c, auto_drain=True)
    r = _result(tc, _post(tc).json()["job_id"])
    assert (r.status_code, r.json()["code"]) == (503, "IMPORT_NOT_FINISHED")


def test_import_same_key_one_job():
    backend, c = new_world()
    tc = client(c)
    first, second = _post(tc, "import-key-01"), _post(tc, "import-key-01")
    assert (second.status_code, second.json()) == (202, first.json())
    assert len(backend.jobs.rows) == 1
    other = _post(tc, "import-key-01", CV + "more")
    assert (other.status_code, other.json()["code"]) == (422, "IDEMPOTENCY_MISMATCH")


def test_import_counts_in_the_hourly_limit_not_the_cap():
    backend, c = new_world()
    for _ in range(3):  # over any concurrency cap
        backend.jobs.insert(
            None,
            JobRow(
                str(uuid.uuid4()),
                str(uuid.uuid4()),
                USER_A,
                "generate",
                "running",
                created_at=c.job_clock.now() - timedelta(minutes=30),
            ),
        )
    tc = client(c)
    assert [_post(tc).status_code for _ in range(7)] == [202] * 7
    refused = _post(tc)
    assert (refused.status_code, refused.json()["code"]) == (429, "RATE_LIMITED")
    assert refused.json()["retry_after"] == 1800 and refused.headers["Retry-After"] == "1800"
    assert len(backend.jobs.rows) == 10
    with pytest.raises(CreationRateLimited):
        asyncio.run(start_import(c, USER_A, CV, None))


def test_import_queue_down_writes_nothing():
    backend, c = new_world()
    backend.queue.down = True
    r = _post(client(c))
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    assert backend.jobs.rows == {}


def test_import_enqueue_failure_abandons_and_frees_the_key(monkeypatch):
    backend, c = new_world()
    enqueue = backend.queue.enqueue

    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    monkeypatch.setattr(backend.queue, "enqueue", down)
    tc = client(c)
    assert _post(tc, "import-key-02").status_code == 503
    (job,) = backend.jobs.rows.values()
    assert (job.status, job.error_code) == ("failed", "QUEUE_UNAVAILABLE")
    assert (job.input, job.idempotency_key) == (None, None)
    monkeypatch.setattr(backend.queue, "enqueue", enqueue)
    assert _post(tc, "import-key-02").status_code == 202


def test_import_stands_when_the_abandon_cannot_be_written(monkeypatch):
    """The job may still be queued: the reaper enqueues it again, so the start is a 202."""
    backend, c = new_world()

    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    def db_down(*args, **kwargs):
        raise DbUnavailable

    monkeypatch.setattr(backend.queue, "enqueue", down)
    monkeypatch.setattr(backend.jobs, "transition", db_down)
    r = _post(client(c))
    assert r.status_code == 202
    assert backend.jobs.rows[r.json()["job_id"]].status == "queued"


def test_import_requeued_by_the_reaper_runs_again():
    """A lost worker's import keeps its text and starts over (it has no checkpoint)."""
    backend, c = new_world()
    backend.llm.push("profile_import", PROFILE)
    job_id = asyncio.run(start_import(c, USER_A, CV, None))
    now = c.job_clock.now()
    assert backend.jobs.claim(job_id, 1, now) is not None
    backend.clock.advance(120)
    asyncio.run(reap({"c": c, "reaper_seen": set()}))
    asyncio.run(run_due(c))
    job = backend.jobs.rows[job_id]
    assert (job.status, job.attempt) == ("succeeded", 2)
