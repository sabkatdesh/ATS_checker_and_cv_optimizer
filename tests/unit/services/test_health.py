import psycopg
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.config.schema_version import EXPECTED_SCHEMA
from app.config.settings import AppSettings
from app.container import Container
from app.services.health import check_health
from tests.fakes.recording_pool import RecordingPool


class FakeRedis:
    def __init__(self, *, down: bool = False, beat: bool = True) -> None:
        self.down, self.beat = down, beat

    def exists(self, _key: str) -> int:
        if self.down:
            raise RedisConnectionError("redis://secret-host")
        return int(self.beat)

    def ping(self) -> bool:
        return bool(self.exists(""))  # the beat flag doubles as the answer

    def close(self) -> None:
        pass


def container(version: str | None = EXPECTED_SCHEMA, *, redis: bool = True) -> Container:
    pool = RecordingPool(rows=[] if version is None else [{"v": version}])
    extra = {"redis": {"url": "redis://r.internal:6379/0"}} if redis else {}
    return Container(AppSettings(_env_file=None, env="test", **extra), pool=pool)


def up(_c: Container) -> FakeRedis:
    client = FakeRedis()
    client.ping = lambda: True  # type: ignore[method-assign]
    return client


def test_everything_up() -> None:
    found = check_health(container(), deep=True, redis_for=up)
    assert found == {"db": "ok", "schema": "ok", "redis": "ok", "worker": "ok"}


def test_ready_does_not_ask_about_the_worker() -> None:
    assert "worker" not in check_health(container(), deep=False, redis_for=up)


def test_a_missing_beat_is_a_down_worker() -> None:
    client = FakeRedis(beat=False)
    client.ping = lambda: True  # type: ignore[method-assign]
    found = check_health(container(), deep=True, redis_for=lambda _c: client)
    assert found["worker"] == "down"
    assert found["redis"] == "ok"


def test_redis_down_names_no_host() -> None:
    found = check_health(container(), deep=True, redis_for=lambda _c: FakeRedis(down=True))
    assert (found["redis"], found["worker"]) == ("down", "down")
    assert "secret-host" not in str(found)


@pytest.mark.parametrize(
    ("version", "expected"),
    [(None, "behind"), ("20200101000000", "behind"), ("29990101000000", "ok")],
)
def test_schema_must_not_be_older_than_expected(version: str | None, expected: str) -> None:
    found = check_health(container(version, redis=False), deep=False)
    assert found == {"db": "ok", "schema": expected}


def test_database_down_is_reported_without_asking_the_schema() -> None:
    c = container(redis=False)
    c.pool.raise_on_connect = psycopg.OperationalError("password=secret")  # type: ignore[attr-defined]
    assert check_health(c, deep=False) == {"db": "down", "schema": "unknown"}


def test_results_are_cached_for_a_few_seconds() -> None:
    c, clock = container(redis=False), [100.0]
    check_health(c, deep=False, now=lambda: clock[0])
    queries = len(c.pool.log)  # type: ignore[attr-defined]
    check_health(c, deep=False, now=lambda: clock[0] + 4)
    assert len(c.pool.log) == queries  # type: ignore[attr-defined]
    check_health(c, deep=False, now=lambda: clock[0] + 6)
    assert len(c.pool.log) > queries  # type: ignore[attr-defined]
