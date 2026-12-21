"""The privacy sweep for lines the app does not write: Arq, uvicorn, asyncio and Redis clients
put exception text into their own logs, and FastAPI echoes an invalid body in its 422."""

import asyncio
import logging
import logging.config

import pytest
from arq.connections import RedisSettings as ArqRedisSettings
from arq.connections import create_pool
from pydantic import SecretStr
from redis.exceptions import RedisError
from uvicorn.config import LOGGING_CONFIG

from app.config.queue_settings import RedisSettings
from app.config.settings import AppSettings
from app.observability.logging import configure_logging
from app.workers import worker as worker_mod
from tests.contract.ports_env import needs_redis
from tests.fakes.sentry_capture import PII_DEPRECATION
from tests.integration.jobs.cancel_world import astart_job
from tests.integration.jobs.privacy_world import (
    CV,
    CV_TEXT,
    DSN,
    EMAIL,
    FAILURE,
    PHONE,
    REDIS,
    TOKEN,
    raising,
)
from tests.integration.jobs.runner_world import script

pytestmark = pytest.mark.filterwarnings(PII_DEPRECATION)


@pytest.fixture
def uvicorn_logging():
    """uvicorn's own handlers, as they are when it imports the app; the loggers are restored."""
    loggers = [logging.getLogger(n) for n in ("uvicorn", "uvicorn.error", "uvicorn.access")]
    before = [(log.handlers[:], log.propagate, log.level) for log in loggers]
    yield lambda: logging.config.dictConfig(LOGGING_CONFIG)
    for log, (handlers, propagate, level) in zip(loggers, before, strict=True):
        log.handlers[:], log.propagate = handlers, propagate
        log.setLevel(level)


def _arq_failure_line() -> None:
    """What Arq's worker logs when an exception escapes a task."""
    try:
        raise RuntimeError(FAILURE)
    except RuntimeError as exc:
        logging.getLogger("arq.worker").exception(
            "%6.2fs ! %s failed, %s: %s", 0.1, "id:1:generate", type(exc).__name__, exc
        )


def _settings(leaks) -> AppSettings:
    url = SecretStr("redis://127.0.0.1:1/15")
    return AppSettings(
        _env_file=None, env="test", redis=RedisSettings(url=url), sentry_dsn=leaks.dsn
    )


def test_worker_process_logs_through_the_scrubber(leaks, monkeypatch):
    """`python -m app.workers.worker` sets up the JSON logs and Sentry before Arq starts."""

    def run_worker(kwargs) -> None:
        _arq_failure_line()
        logging.getLogger("jobs").error("an event with that line among its breadcrumbs")

    monkeypatch.setattr(worker_mod, "use_selector_loop", lambda: None)
    monkeypatch.setattr(worker_mod, "load_settings", lambda: _settings(leaks))
    monkeypatch.setattr(worker_mod, "run_worker", run_worker)
    worker_mod.main()
    leaks.assert_nothing_leaked()
    assert any("generate failed, RuntimeError" in line for line in leaks.log_events())
    assert leaks.sentry and "breadcrumbs" in leaks.sentry[-1]


def test_redis_connection_errors_are_logged_without_their_text(leaks):
    """Arq retries a lost Redis and logs each error, as an exception or already as text."""
    configure_logging(AppSettings(_env_file=None).obs)
    log = logging.getLogger("arq.connections")
    line = "redis connection error %s:%s %s %s, %s retries remaining..."
    crash = ConnectionError(FAILURE)
    for error in (crash, str(crash), repr(crash)):
        log.warning(line, "cache.internal", 6380, "ConnectionError", error, 4)
    leaks.assert_nothing_leaked()
    said = "redis connection error cache.internal:6380 ConnectionError"
    assert leaks.log_events() == {
        f"{said} ConnectionError, 4 retries remaining...",
        f"{said} [text], 4 retries remaining...",
    }
    assert len(leaks.log.getvalue().splitlines()) == 3


def test_arqs_own_connection_line_keeps_only_the_error_type(leaks):
    configure_logging(AppSettings(_env_file=None).obs)
    dead = ArqRedisSettings(port=1, conn_timeout=1, conn_retries=1, conn_retry_delay=0)
    with pytest.raises(RedisError) as failed:
        asyncio.run(create_pool(dead))
    lines = [e for e in leaks.log_events() if "redis connection error" in e]
    assert lines and all(str(failed.value) not in line for line in lines)


@needs_redis
def test_a_real_arq_worker_logs_no_exception_text(leaks):
    from tests.integration.jobs.test_arq_smoke import _arq_world, _stop, _until

    backend, c, worker = _arq_world(script())
    configure_logging(c.settings.obs)
    backend.jobs.claim = raising(RuntimeError(FAILURE))  # type: ignore[method-assign]

    async def main() -> None:
        task = asyncio.create_task(worker().async_run())
        try:
            await astart_job(c)
            await _until(lambda: "failed, RuntimeError" in leaks.log.getvalue(), 30)
        finally:
            await _stop(task, c)

    asyncio.run(main())
    leaks.assert_nothing_leaked()


def test_uvicorn_logs_go_through_the_scrubber(leaks, uvicorn_logging):
    uvicorn_logging()
    configure_logging(AppSettings(_env_file=None).obs)
    crash = RuntimeError(FAILURE)
    logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=crash)
    request = ("1.2.3.4:5", "GET", f"/jobs/x/events?token={TOKEN}", "1.1", 404)
    logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', *request)
    leaks.assert_nothing_leaked()
    assert len(leaks.log.getvalue().splitlines()) == 2  # once each, not also by uvicorn


def test_a_lost_task_is_logged_without_its_exception(leaks):
    configure_logging(AppSettings(_env_file=None).obs)

    async def main() -> None:
        async def fail() -> None:
            raise RuntimeError(FAILURE)

        task = asyncio.create_task(fail())
        await asyncio.sleep(0)
        del task

    asyncio.run(main())
    leaks.assert_nothing_leaked()
    assert "Task exception was never retrieved" in leaks.log_events()


def test_secrets_in_free_text_are_masked(leaks):
    configure_logging(AppSettings(_env_file=None).obs)
    encoded = EMAIL.replace("@", "%40")
    for secret in (EMAIL, encoded, PHONE, f"Bearer {TOKEN}", TOKEN, DSN, REDIS):
        logging.getLogger("some.library").warning("cannot use %s now", secret)
    leaks.assert_nothing_leaked()
    assert len(leaks.log_events()) >= 5


def test_an_invalid_body_is_not_echoed(leaks):
    s = leaks.scene("invalid")
    for kw in ({"json": {"cv_text": [CV_TEXT]}}, {"json": {CV: 1}}, {"content": CV_TEXT}):
        r = s.call("POST", "/profile/import-cv", **kw)
        assert r.status_code == 422
        assert all(set(e) == {"type", "loc", "msg"} for e in r.json()["detail"])
    leaks.assert_nothing_leaked()
