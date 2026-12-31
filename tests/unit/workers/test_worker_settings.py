"""The Arq worker's settings: the task functions, the queue limits, the reaper cron, wiring."""

import asyncio
import sys

import pytest
from arq.worker import Worker
from pydantic import SecretStr

from app.config.queue_settings import QueueSettings, RedisSettings
from app.config.settings import AppSettings, ConfigError
from app.rendering.pooled import PooledCoverLetterRenderer
from app.rendering.process_pool import RenderFailed
from app.workers import worker as mod
from app.workers.reaper import reap
from app.workers.run_gate import BUSY_DEFER_S, RunGate
from tests.fakes.fake_blob_storage import FakeBlobStorage
from tests.fakes.memory_session_repos import MemoryRenderRepo


def _settings(**queue) -> AppSettings:
    return AppSettings(
        _env_file=None,
        env="test",
        redis=RedisSettings(url=SecretStr("redis://127.0.0.1:6399/15")),
        queue=QueueSettings(**queue),
    )


def test_worker_settings_registers_functions():
    kw = mod.worker_kwargs(_settings())
    names = sorted(f.name for f in kw["functions"])
    assert names == [
        "cover_letter",
        "enforce_cancel",
        "generate",
        "import_profile",
        "resume",
        "resume_cover_letter",
    ]
    job, upkeep = kw["cron_jobs"]  # the reaper every minute, the daily upkeep, nothing else
    assert (upkeep.name, upkeep.run_at_startup) == ("cron:maintenance", False)
    assert job.coroutine is reap
    assert (job.second, job.minute, job.hour, job.day) == (0, None, None, None)
    assert job.unique is True and job.run_at_startup is False
    q = QueueSettings()
    assert (kw["max_jobs"], kw["job_timeout"], kw["poll_delay"]) == (
        q.max_jobs + 1,  # the extra slot is for the reaper and enforce_cancel
        q.job_timeout_s,
        q.poll_delay_s,
    )
    assert kw["allow_abort_jobs"] is True and kw["keep_result"] == 0
    assert "handle_signals" not in kw  # Arq's default
    assert kw["on_startup"] is mod.on_startup and kw["on_shutdown"] is mod.on_shutdown
    assert kw["ctx"]["settings"].queue == q
    assert kw["job_completion_wait"] == q.shutdown_grace_s == 25


def test_a_run_put_back_for_a_slot_never_runs_out_of_tries():
    """Arq fails a job after max_tries (5 by default), and each put-back is a try."""
    q = QueueSettings()
    tries = {f.name: f.max_tries for f in mod.worker_kwargs(_settings())["functions"]}
    assert tries.pop("enforce_cancel") is None
    assert all(n * BUSY_DEFER_S > q.queued_fail_after_s for n in tries.values())


def test_worker_settings_follow_queue_settings():
    kw = mod.worker_kwargs(_settings(max_jobs=5, job_timeout_s=60, poll_delay_s=0.2))
    assert (kw["max_jobs"], kw["job_timeout"], kw["poll_delay"]) == (6, 60, 0.2)


def test_worker_builds_an_arq_worker_without_connecting():
    worker = Worker(**mod.worker_kwargs(_settings()))
    tasks = {
        "generate",
        "resume",
        "resume_cover_letter",
        "cover_letter",
        "import_profile",
        "enforce_cancel",
    }
    assert set(worker.functions) == tasks | {"cron:reap", "cron:maintenance"}
    assert worker.allow_abort_jobs is True


def test_worker_needs_redis():
    with pytest.raises(ConfigError):
        mod.worker_kwargs(AppSettings(_env_file=None, env="test"))


def test_the_redis_url_is_never_in_the_settings_repr():
    assert "6399" not in repr(mod.worker_kwargs(_settings())["ctx"]["settings"].redis)


def test_startup_builds_the_container_and_shutdown_closes_it():
    ctx: dict = {"settings": AppSettings(_env_file=None, env="test")}
    asyncio.run(mod.on_startup(ctx))
    c = ctx["c"]
    assert c.settings is ctx["settings"] and ctx["reaper_seen"] == set()
    assert isinstance(ctx["gate"], RunGate) and ctx["gate"].draining is False
    asyncio.run(mod.on_shutdown(ctx))
    assert c._closed is True  # noqa: SLF001
    assert ctx["gate"].draining is True
    asyncio.run(mod.on_shutdown(ctx))  # a second call (see restart.run_worker) does nothing


def test_startup_renders_through_a_pool_that_shutdown_closes():
    settings = AppSettings(
        _env_file=None, env="test", queue=QueueSettings(max_jobs=3, render_timeout_s=7)
    )
    ctx: dict = {"settings": settings}
    asyncio.run(mod.on_startup(ctx))
    pool = ctx["render_pool"]
    assert isinstance(ctx["c"].make_cover_letter_renderer(), PooledCoverLetterRenderer)
    assert (pool._max_workers, pool._timeout_s) == (3, 7)  # noqa: SLF001
    asyncio.run(mod.on_shutdown(ctx))
    with pytest.raises(RenderFailed):
        pool.render(bytes)


def test_shutdown_after_a_failed_startup_does_nothing():
    asyncio.run(mod.on_shutdown({"settings": _settings()}))


@pytest.mark.skipif(sys.platform != "win32", reason="the policy is only forced on Windows")
def test_selector_loop_on_windows():
    old = asyncio.get_event_loop_policy()
    try:
        mod.use_selector_loop()
        assert isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy)
    finally:
        asyncio.set_event_loop_policy(old)


def test_worker_builds_one_render_pool():
    """Previews of a finished run and the finish itself use the worker's own warmed pool."""
    from app.rendering.render_job import warm_child

    settings = AppSettings(_env_file=None, env="test", queue=QueueSettings(max_jobs=3))
    ctx = {"settings": settings}
    asyncio.run(mod.on_startup(ctx))
    try:
        c = ctx["c"]
        c._storage, c._renders = FakeBlobStorage(), MemoryRenderRepo()  # noqa: SLF001
        service = c.render_service
        assert service._pool is ctx["render_pool"]
        assert ctx["render_pool"]._initializer is warm_child
    finally:
        ctx["render_pool"].close()
