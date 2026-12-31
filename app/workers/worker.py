"""The Arq worker: `uv run python -m app.workers.worker`.

`worker_kwargs(settings)` is everything the Worker needs: the task functions, the Redis
connection and the queue limits from QueueSettings. Run it through `main()`, not the `arq` CLI:
on Windows the selector event loop must be in place before Arq creates its loop, and the CLI
would also not see the Redis URL from our settings.

`on_startup` builds the Container into ctx["c"] (each task reads it), with the render pool, and
the RunGate that bounds the heavy runs; `on_shutdown` hands unfinished jobs over, then closes the
render pool, the Redis clients and the DB pool.

A Redis outage ends an Arq Worker; `main()` then starts a new one (app/workers/restart.py).

Arq gets max_jobs + 1 slots: the gate keeps the extra one for the reaper and enforce_cancel.
"""

import asyncio
import os
import sys
from typing import Any

import structlog
from arq import cron
from arq.worker import func

from app.adapters.queue.arq_queue import DEFAULT_QUEUE_NAME, make_arq_redis
from app.config.deploy_checks import worker_problems
from app.config.settings import AppSettings, ConfigError, load_settings
from app.container import Container
from app.container_jobs import JobPorts
from app.observability.logging import configure_logging
from app.observability.sentry import init_sentry
from app.rendering.process_pool import RenderPool
from app.rendering.render_job import warm_child
from app.workers.beat import beat_forever
from app.workers.reaper import reap
from app.workers.restart import keep_running, run_worker
from app.workers.run_gate import MAX_TRIES, RunGate
from app.workers.shutdown import graceful_shutdown
from app.workers.tasks.cover_letter import cover_letter
from app.workers.tasks.enforce_cancel import enforce_cancel
from app.workers.tasks.generate import generate
from app.workers.tasks.import_profile import import_profile
from app.workers.tasks.maintenance import maintenance
from app.workers.tasks.resume import resume, resume_cover_letter

_log = structlog.get_logger("worker")

RUNS = (generate, resume, resume_cover_letter, cover_letter, import_profile)  # through the RunGate
CRON_JOBS = (
    cron(reap, second=0),  # every minute
    cron(maintenance, hour=21, minute=0),  # daily upkeep
)


def use_selector_loop() -> None:
    """Arq runs on the selector loop on Windows (spike M6 Task 0); no-op elsewhere."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


async def on_startup(ctx: dict[str, Any]) -> None:
    settings: AppSettings = ctx["settings"]
    q = settings.queue
    ctx["render_pool"] = RenderPool.from_settings(q, max_workers=q.max_jobs, initializer=warm_child)
    ctx["c"] = Container(settings, job_ports=JobPorts(render_pool=ctx["render_pool"]))
    ctx["gate"] = RunGate(q.max_jobs)
    ctx["reaper_seen"] = set()  # orphan holds this worker's reaper has already met
    if "redis" in ctx:  # Arq puts its client there
        ctx["beat"] = asyncio.create_task(beat_forever(ctx["redis"]))
    loop = type(asyncio.get_running_loop()).__name__
    _log.info("worker.started", loop=loop, max_jobs=q.max_jobs)


async def on_shutdown(ctx: dict[str, Any]) -> None:
    c: Container | None = ctx.get("c")
    if c is None or ctx.get("shut_down"):  # nothing started, or Arq has called this already
        return
    ctx["shut_down"] = True
    if beat := ctx.get("beat"):
        beat.cancel()
    try:
        await graceful_shutdown(ctx, ctx["settings"].queue.shutdown_grace_s)
    finally:
        await asyncio.to_thread(ctx["render_pool"].close)
        await c.aclose_job_clients()
        c.close()
        _log.info("worker.stopped")


def worker_kwargs(settings: AppSettings, *, queue_name: str = DEFAULT_QUEUE_NAME) -> dict[str, Any]:
    """Worker(**worker_kwargs(settings)). The Redis URL is never logged."""
    url = settings.redis.url
    if url is None:
        raise ConfigError("The worker needs REDIS__URL")
    q = settings.queue
    timeout = settings.redis.socket_timeout_s
    return {
        "functions": [
            *(func(f, name=f.__name__, max_tries=MAX_TRIES) for f in RUNS),
            func(enforce_cancel, name=enforce_cancel.__name__),
        ],
        "cron_jobs": list(CRON_JOBS),
        "redis_pool": make_arq_redis(url, queue_name=queue_name, socket_timeout_s=timeout),
        "queue_name": queue_name,
        "max_jobs": q.max_jobs + 1,
        "job_timeout": q.job_timeout_s,
        "poll_delay": q.poll_delay_s,
        "job_completion_wait": q.shutdown_grace_s,
        "allow_abort_jobs": True,
        "keep_result": 0,
        "on_startup": on_startup,
        "on_shutdown": on_shutdown,
        "ctx": {"settings": settings},
    }


def main() -> None:
    use_selector_loop()
    settings = load_settings()
    missing = worker_problems(settings, os.environ)
    if missing:
        raise ConfigError("; ".join(missing))
    configure_logging(settings.obs)  # as the API does: redacted JSON, no exception text
    init_sentry(settings)
    keep_running(lambda: run_worker(worker_kwargs(settings)))


if __name__ == "__main__":
    main()
