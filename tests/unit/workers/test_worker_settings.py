"""The Arq worker's settings: the four task functions, the queue limits, no cron yet."""

import asyncio
import sys

import pytest
from arq.worker import Worker
from pydantic import SecretStr

from app.config.queue_settings import QueueSettings, RedisSettings
from app.config.settings import AppSettings, ConfigError
from app.workers import worker as mod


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
    assert names == ["enforce_cancel", "generate", "resume", "resume_cover_letter"]
    assert kw["cron_jobs"] == []  # the reaper cron comes with Task 11
    q = QueueSettings()
    assert (kw["max_jobs"], kw["job_timeout"], kw["poll_delay"]) == (
        q.max_jobs,
        q.job_timeout_s,
        q.poll_delay_s,
    )
    assert kw["allow_abort_jobs"] is True and kw["keep_result"] == 0
    assert "handle_signals" not in kw  # Arq's default
    assert kw["on_startup"] is mod.on_startup and kw["on_shutdown"] is mod.on_shutdown
    assert kw["ctx"]["settings"].queue == q


def test_worker_settings_follow_queue_settings():
    kw = mod.worker_kwargs(_settings(max_jobs=5, job_timeout_s=60, poll_delay_s=0.2))
    assert (kw["max_jobs"], kw["job_timeout"], kw["poll_delay"]) == (5, 60, 0.2)


def test_worker_builds_an_arq_worker_without_connecting():
    worker = Worker(**mod.worker_kwargs(_settings()))
    assert set(worker.functions) == {"generate", "resume", "resume_cover_letter", "enforce_cancel"}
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
    assert c.settings is ctx["settings"]
    asyncio.run(mod.on_shutdown(ctx))
    assert c._closed is True  # noqa: SLF001


@pytest.mark.skipif(sys.platform != "win32", reason="the policy is only forced on Windows")
def test_selector_loop_on_windows():
    old = asyncio.get_event_loop_policy()
    try:
        mod.use_selector_loop()
        assert isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy)
    finally:
        asyncio.set_event_loop_policy(old)
