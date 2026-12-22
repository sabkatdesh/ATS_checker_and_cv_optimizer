"""Round trips and latency of the two job starts, on the dev database and the local Redis.

    M6_LIVE=1 M4_PROJECT_REF=<dev project> uv run python scripts/measure_start.py

Runs the app in this process (fake LLM, no worker, Redis db 15) as the two live test users:
prints every round trip of one warm POST /sessions/start and one POST /profile/import-cv, then
p50/p95 of `--starts` starts one after another and `--parallel` at a time. What it created is
deleted. Uses the live suite's harness (tests/live), so its gate and environment variables too.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import statistics
import sys
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import redis  # noqa: E402

from app.config.db_settings import DbSettings  # noqa: E402
from app.config.queue_settings import RedisSettings  # noqa: E402
from app.config.settings import AppSettings  # noqa: E402
from app.container import Container  # noqa: E402
from app.main import create_app  # noqa: E402
from scripts.load_smoke_jobs import load_env, p95  # noqa: E402
from tests.integration.test_pipeline_offline_fake import JD  # noqa: E402
from tests.live._env import REDIS_TEST_URL, LiveEnv  # noqa: E402
from tests.live._session import live_session  # noqa: E402
from tests.live._trace import Trace, traced  # noqa: E402

LIMITS = {
    "job_creations_per_hour": 10_000,
    "never_paid_daily_generations": 10_000,
    "concurrency_never_paid": 10_000,
    "api_per_min_user": 10_000,
}
IN_REGION_MS = 2
CV_TEXT = "Backend engineer with ten years of Python. " * 5


def build(live: LiveEnv) -> Container:
    client = redis.Redis.from_url(REDIS_TEST_URL)
    client.flushdb()
    client.close()
    settings = AppSettings(
        _env_file=None,
        env="test",
        auth={"supabase_url": live.remote.base_url},
        llm={"default_provider": "fake"},
        db=DbSettings(dsn=live.remote.db_dsn),
        redis=RedisSettings(url=REDIS_TEST_URL),
        supabase_secret_key=live.remote.secret_key,
        limits=LIMITS,
    )
    return Container(settings)


class Caller:
    def __init__(self, http: httpx.AsyncClient, tokens: list[str]) -> None:
        self._http, self._tokens, self._n = http, tokens, 0

    async def _post(self, path: str, body: dict[str, str]) -> float:
        token = self._tokens[self._n % len(self._tokens)]
        self._n += 1
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4())}
        began = time.perf_counter()
        reply = await self._http.post(path, json=body, headers=headers)
        took = (time.perf_counter() - began) * 1000
        if reply.status_code != 202:
            raise RuntimeError(f"{path}: HTTP {reply.status_code}")
        return took

    async def start(self) -> float:
        return await self._post("/sessions/start", {"job_description": JD})

    async def import_cv(self) -> float:
        return await self._post("/profile/import-cv", {"cv_text": CV_TEXT})


def show(title: str, trace: Trace) -> None:
    print(f"\n{title}: {len(trace.db)} database, {len(trace.redis)} Redis round trips")
    for who, count in Counter(who for who, _ in trace.db).items():
        print(f"  {count:3}  {who}")
    for i, (who, words) in enumerate(trace.db, start=1):
        print(f"    {i:2}. {who}: {words}")
    print("    redis:", ", ".join(trace.redis))


def times(title: str, took: list[float]) -> None:
    print(f"{title}: p50 {statistics.median(took):.0f} ms, p95 {p95(took):.0f} ms, n={len(took)}")


async def measure(caller: Caller, args: argparse.Namespace) -> None:
    for _ in range(args.warm):  # the pool's connections, the signing keys, imports
        await asyncio.gather(*(caller.start() for _ in range(4)))
    await asyncio.sleep(2)  # the pool grows in the background: not part of a request
    with traced() as trace:
        took = await caller.start()
    show("POST /sessions/start", trace)
    print(f"    projected in region: {len(trace.db) * IN_REGION_MS} ms of database + compute")
    print(f"    took {took:.0f} ms here")
    with traced() as trace:
        await caller.import_cv()
    show("POST /profile/import-cv", trace)
    print()
    times("sequential", [await caller.start() for _ in range(args.starts)])
    slots = asyncio.Semaphore(args.parallel)

    async def one() -> float:
        async with slots:
            return await caller.start()

    together = await asyncio.gather(*(one() for _ in range(args.starts)))
    times(f"{args.parallel} at a time", list(together))


async def main_async(args: argparse.Namespace) -> None:
    with live_session() as s:
        for user_id in s.live.users:
            s.db.fund(user_id, 20 * (args.starts + 10))
        print(f"one database round trip from here: {s.db.round_trip_ms():.0f} ms")
        tokens = [s.token(user_id) for user_id in s.live.users]
        container = build(s.live)
        try:
            transport = httpx.ASGITransport(create_app(container))
            async with httpx.AsyncClient(
                transport=transport, base_url="http://measure", timeout=60
            ) as http:
                await measure(Caller(http, tokens), args)
            print(f"one database round trip afterwards: {s.db.round_trip_ms():.0f} ms")
        finally:
            await container.aclose_job_clients()
            container.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--starts", type=int, default=30)
    parser.add_argument("--parallel", type=int, default=10)
    parser.add_argument("--warm", type=int, default=2)
    args = parser.parse_args(argv)
    if not load_env():
        return 2
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main_async(args), loop_factory=asyncio.SelectorEventLoop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
