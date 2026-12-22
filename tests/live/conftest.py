"""The live job suite: the real API, real workers, real Postgres (dev project) and real Redis,
with the fake LLM. Opt-in; see _env.py for the gate and how to run it.

Without M6_LIVE=1 every test here is skipped at collection and nothing connects anywhere.
"""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import redis
from psycopg_pool import ConnectionPool

from app.adapters.db.pool import make_pool
from app.config.db_settings import DbSettings
from app.config.queue_settings import RedisSettings
from app.config.settings import AppSettings
from app.container import Container
from tests.live._client import LiveUser
from tests.live._db import LiveDb
from tests.live._env import (
    LIVE_DIR,
    REDIS_APP_URL,
    REDIS_TEST_URL,
    SKIP_REASON,
    LiveEnv,
    live_enabled,
    load_live_env,
)
from tests.live._procs import Stack
from tests.live._session import opened, sign_in

# The suites start far more than one person may.
LIMITS = {
    "job_creations_per_hour": 10_000,
    "never_paid_daily_generations": 10_000,
    "concurrency_never_paid": 100,
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if live_enabled():
        return
    for item in items:
        if LIVE_DIR in item.path.parents:
            item.add_marker(pytest.mark.skip(reason=SKIP_REASON))


@pytest.fixture(scope="session")
def live() -> LiveEnv:
    if not live_enabled():
        pytest.skip(SKIP_REASON)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its lines carry signed URLs
    env = load_live_env()
    for url in (REDIS_APP_URL, REDIS_TEST_URL):
        client = redis.Redis.from_url(url, socket_connect_timeout=2)
        try:
            client.ping()
        except redis.RedisError:
            pytest.exit("the live suite needs Redis on 127.0.0.1:6380", returncode=2)
        finally:
            client.close()
    return env


@pytest.fixture(scope="session")
def pool(live: LiveEnv) -> Iterator[ConnectionPool]:
    """The app's own pool as app_backend, for what runs inside the pytest process."""
    pool = make_pool(DbSettings(dsn=live.remote.db_dsn, connect_timeout_s=30, pool_max=4))
    pool.open(wait=True, timeout=30)
    yield pool
    pool.close()


@pytest.fixture(scope="session")
def live_db(live: LiveEnv) -> Iterator[LiveDb]:
    with opened(live) as db:
        yield db


@pytest.fixture
def db(live_db: LiveDb, live: LiveEnv) -> Iterator[LiveDb]:
    """Both users funded and with no job of an earlier test; what the test makes is deleted."""
    for user_id in live.users:
        live_db.fund(user_id)
    yield live_db
    live_db.clean()


@pytest.fixture
def redis_app() -> Iterator[redis.Redis]:
    """Redis db 0, which the API and the workers use."""
    client = redis.Redis.from_url(REDIS_APP_URL)
    yield client
    client.close()


@pytest.fixture
def stack(db: LiveDb, live: LiveEnv, tmp_path: Path, redis_app: redis.Redis) -> Iterator[Stack]:
    """Starts nothing by itself: stack.api(...) and stack.worker(...)."""
    redis_app.flushdb()  # no delivery of an earlier test
    stack = Stack(live, tmp_path)
    yield stack
    stack.close()


@pytest.fixture(scope="session")
def token(live: LiveEnv) -> Callable[[str], str]:
    return lambda user_id: sign_in(live, user_id)


@pytest.fixture
def user_a(live: LiveEnv, token: Callable[[str], str]) -> Iterator[LiveUser]:
    user = LiveUser(live.user_a, token(live.user_a))
    yield user
    user.close()


@pytest.fixture
def user_b(live: LiveEnv, token: Callable[[str], str]) -> Iterator[LiveUser]:
    user = LiveUser(live.user_b, token(live.user_b))
    yield user
    user.close()


@pytest.fixture
def container(live: LiveEnv, pool: ConnectionPool, db: LiveDb) -> Callable[..., Container]:
    """The app's wiring inside the pytest process: real Postgres, Redis db 15, the fake LLM.
    Never close() one: the pool is shared."""

    def build(
        latency_s: dict[str, float] | None = None,
        limits: dict[str, int] | None = None,
        **overrides: Any,
    ) -> Container:
        client = redis.Redis.from_url(REDIS_TEST_URL)
        client.flushdb()
        client.close()
        settings = AppSettings(
            _env_file=None,
            env="test",
            auth={"supabase_url": live.remote.base_url},
            llm={"default_provider": "fake", "fake_latency_s": latency_s or {}},
            db=DbSettings(dsn=live.remote.db_dsn, connect_timeout_s=30),
            redis=RedisSettings(url=REDIS_TEST_URL),
            supabase_secret_key=live.remote.secret_key,
            limits=LIMITS | (limits or {}),
        )
        return Container(settings, pool=pool, **overrides)

    return build
