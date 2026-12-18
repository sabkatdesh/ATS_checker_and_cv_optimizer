"""Helpers for the Stop tests: a funded world, priced jobs in any status, and the routes."""

import asyncio
import math
import uuid

from fastapi.testclient import TestClient

from app.container import Container
from app.main import create_app
from app.ports.credits import NewSession
from app.ports.jobs import JobRow
from app.services.job_start import start_generation
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import JobClient
from tests.integration.jobs.runner_world import script, world
from tests.pipeline.helpers import persona_jd_text

FEE = 2  # pricing.yaml analysis_fee


def captured_for(price: int, progress: str) -> int:
    """What a cancel keeps: nothing before the analysis, the fee after it, half once rewriting."""
    return {"not_analysed": 0, "analysed": FEE, "rewrite_started": price - math.ceil(price / 2)}[
        progress
    ]


def new_world(steps=None) -> tuple[FakeBackend, Container]:
    return world(steps or script())


def start_job(c: Container, price: int = 8) -> JobRow:
    """A queued generate job with its session and a hold of `price`, as POST /sessions/start."""
    return asyncio.run(astart_job(c, price))


async def astart_job(c: Container, price: int = 8) -> JobRow:
    sid = str(uuid.uuid4())
    new = NewSession(
        user_id=USER_A,
        session_id=sid,
        jd_text=persona_jd_text(),
        source_cv={},
        options={"cover_letter": False},
        template_id="classic",
        paid_tier="standard",
        price_credits=price,
    )
    result = await start_generation(c, USER_A, new, price, f"key-{sid}")
    job = c.jobs.get_any(result.job_id)
    assert job is not None
    return job


def claim(
    backend: FakeBackend, c: Container, job: JobRow, progress: str = "not_analysed"
) -> JobRow:
    """A worker claimed the job (session running) and the run reached `progress`. The queue's
    delivery is taken off the queue, as a worker's dequeue does (nothing left to abort)."""
    entry = backend.queue._entries[f"{job.id}:{job.enqueue_seq}"]  # noqa: SLF001 - test world
    entry.state = "done"
    now = c.job_clock.now()
    claimed = backend.jobs.claim(job.id, job.enqueue_seq, now)
    assert claimed is not None
    assert job.session_id is not None
    backend.sessions.transition(USER_A, job.session_id, "queued", None, "running")
    backend.jobs.set_progress(job.id, None, progress, now)
    current = backend.jobs.get_any(job.id)
    assert current is not None
    return current


def ledger(backend: FakeBackend, job: JobRow) -> list[tuple[str, int, int]]:
    rows = [r for r in backend.credits.ledger_rows if r.get("session_id") == job.session_id]
    return [(r["kind"], r["delta_balance"], r["delta_held"]) for r in rows]


def client(c: Container, *, auto_drain: bool = False) -> TestClient:
    tc = JobClient(create_app(c), raise_server_exceptions=False)
    tc.auto_drain = auto_drain
    return tc
