"""The Arq worker: `uv run python -m app.workers.worker`.

`worker_kwargs(settings)` is everything the Worker needs: the task functions, the Redis
connection and the queue limits from QueueSettings. Run it through `main()`, not the `arq` CLI:
on Windows the selector event loop must be in place before Arq creates its loop, and the CLI
would also not see the Redis URL from our settings.

`on_startup` builds the Container into ctx["c"] (each task reads it); `on_shutdown` closes the
Redis clients and the DB pool. A graceful drain on shutdown comes with Task 12.
"""

import asyncio
import sys
from typing import Any

import structlog
from arq import cron
from arq.worker import func, run_worker

from app.adapters.queue.arq_queue import DEFAULT_QUEUE_NAME, make_arq_redis
from app.config.settings import AppSettings, ConfigError, load_settings
from app.container import Container, build_container
from app.workers.reaper import reap
from app.workers.tasks.enforce_cancel import enforce_cancel
from app.workers.tasks.generate import generate
from app.workers.tasks.resume import resume, resume_cover_letter

_log = structlog.get_logger("worker")

FUNCTIONS = (generate, resume, resume_cover_letter, enforce_cancel)
CRON_JOBS = (cron(reap, second=0),)  # every minute


def use_selector_loop() -> None:
    """Arq runs on the selector loop on Windows (spike M6 Task 0); no-op elsewhere."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


async def on_startup(ctx: dict[str, Any]) -> None:
    settings: AppSettings = ctx["settings"]
    ctx["c"] = build_container(settings)
    ctx["reaper_seen"] = set()  # orphan holds this worker's reaper has already met
    loop = type(asyncio.get_running_loop()).__name__
    _log.info("worker.started", loop=loop, max_jobs=settings.queue.max_jobs)


async def on_shutdown(ctx: dict[str, Any]) -> None:
    c: Container | None = ctx.get("c")
    if c is None:
        return
    for name in ("queue", "bus", "limiter"):  # only the ones built, never a new connection
        client = getattr(c, f"_{name}", None)
        close = getattr(client, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception as exc:
                _log.warning("worker.close_failed", client=name, error_type=type(exc).__name__)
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
        "functions": [func(f, name=f.__name__) for f in FUNCTIONS],
        "cron_jobs": list(CRON_JOBS),
        "redis_pool": make_arq_redis(url, queue_name=queue_name, socket_timeout_s=timeout),
        "queue_name": queue_name,
        "max_jobs": q.max_jobs,
        "job_timeout": q.job_timeout_s,
        "poll_delay": q.poll_delay_s,
        "allow_abort_jobs": True,
        "keep_result": 0,
        "on_startup": on_startup,
        "on_shutdown": on_shutdown,
        "ctx": {"settings": settings},
    }


def main() -> None:
    use_selector_loop()
    run_worker(worker_kwargs(load_settings()))


if __name__ == "__main__":
    main()
