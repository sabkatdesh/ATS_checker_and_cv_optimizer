"""The polling fallback: GET /jobs/{id}?after_seq= returns the events after a seq."""

import asyncio

import httpx

from app.main import create_app
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B
from tests.integration.jobs.test_sse import prog, world


def get(c, path, headers=None):
    async def go():
        transport = httpx.ASGITransport(app=create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            return await client.get(path, headers=headers)

    return asyncio.run(go())


def test_poll_endpoint_after_seq():
    _, c, job = world()
    for i in range(505):
        c.job_events.append(job.id, "progress", prog(i % 100).model_dump())
    r = get(c, f"/jobs/{job.id}?after_seq=3", auth_header())
    seqs = [e["seq"] for e in r.json()["events"]]
    assert seqs == list(range(4, 504))  # capped at 500
    assert r.json()["last_seq"] == 505
    other = get(c, f"/jobs/{job.id}?after_seq=3", auth_header(TOKEN_B))
    assert other.status_code == 404
