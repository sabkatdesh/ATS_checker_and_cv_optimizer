"""How many database round trips a job start may take. Each one costs every start its latency,
so a new statement on this path must be folded into an existing one, or raise a budget here on
purpose. Real repositories on a counting pool; the queue, bus and limiter are in memory."""

import asyncio
from dataclasses import replace
from typing import Any

import httpx
import pytest

from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.adapters.db.jobs_repo import PgJobsRepo
from app.config.settings import AppSettings
from app.container import Container
from app.domain.terms import TERMS_VERSION
from app.main import create_app
from tests.fakes.backend import FakeBackend, start_headers
from tests.fakes.counting_pool import CountingPool
from tests.integration.jobs.test_start import JD, PROFILE

# claim the key, read what the start is priced with, start_generation(), store the reply
START_BUDGET = 4
# claim the key, read the account, create_limited_job(), store the reply
IMPORT_BUDGET = 4


def _answer(sql: str, params: Any) -> dict[str, Any] | None:
    if "from public.llm_calls" in sql:
        return {"flags": {}, "day_usd": 0, "month_usd": 0}
    if "insert into public.idempotency_keys" in sql:
        return {"key": params["key"]}
    if "as never_paid" in sql:
        return {
            "cv_data": PROFILE,
            "has_profile": True,
            "never_paid": True,
            "terms_version": TERMS_VERSION,
            "delete_after": None,
            "tiers": {"classic": "standard"},
        }
    if sql.startswith("select terms_version"):
        return {"terms_version": TERMS_VERSION, "delete_after": None}
    if "public.start_generation(" in sql:
        return {"outcome": "started", "reservation": "r", "available": 92, "oldest": None}
    if "public.create_limited_job(" in sql:
        return {"created": True, "oldest": None}
    return None


def _post(path: str, body: dict[str, Any]) -> tuple[httpx.Response, CountingPool, FakeBackend]:
    backend, pool = FakeBackend(), CountingPool(_answer)
    fakes = {k: v for k, v in backend.repos().items() if k in ("auth", "storage")}
    # Without jobs and job_events: the real repositories, on the counting pool.
    ports = replace(backend.repos()["job_ports"], jobs=None, job_events=None)
    settings = AppSettings(_env_file=None, env="test")
    container = Container(
        settings,
        **fakes,
        pool=pool,  # type: ignore[arg-type]
        pipeline=backend.pipeline,
        llm=backend.llm,
        job_ports=ports,
    )

    container.start_guard.check()  # the spend check is cached: a start within 15 s asks nothing
    pool.trips.clear()

    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(container))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            return await http.post(path, json=body, headers=start_headers())

    return asyncio.run(main()), pool, backend


@pytest.mark.parametrize(
    ("path", "body", "budget"),
    [
        ("/sessions/start", {"job_description": JD}, START_BUDGET),
        ("/profile/import-cv", {"cv_text": "Engineer. " * 20}, IMPORT_BUDGET),
    ],
)
def test_a_start_stays_within_its_round_trips(path, body, budget) -> None:
    reply, pool, backend = _post(path, body)
    assert reply.status_code == 202, reply.text
    assert asyncio.run(backend.queue.exists(f"{reply.json()['job_id']}:1"))
    assert len(pool.trips) <= budget, pool.trips


def test_the_pool_counts_what_psycopg_would_send() -> None:

    def held(sql: str, params: Any) -> dict[str, Any] | None:
        return None if "insert into" in sql else dict.fromkeys(("route", "request_hash"), "x")

    pool = CountingPool(held)
    PgIdempotencyStore(pool).begin("u", "k", "R", "h")
    assert len(pool.trips) == 2
    pool = CountingPool(lambda sql, params: {"n": 0})
    PgJobsRepo(pool).count_cap("u")  # an ordinary checkout: BEGIN, statement, COMMIT
    assert len(pool.trips) == 3
