"""What is up: the database, its schema, Redis and the worker. Names parts, never details."""

import time
from collections.abc import Callable
from typing import Any
from weakref import WeakKeyDictionary

import psycopg
from redis import Redis

from app.adapters.db.errors import DbUnavailable
from app.adapters.db.pool import db_health
from app.adapters.redis_common import REDIS_DOWN
from app.config.schema_version import EXPECTED_SCHEMA
from app.config.settings import ConfigError
from app.container import Container
from app.workers.beat import BEAT_KEY

CACHE_S = 5.0
_cache: WeakKeyDictionary[Container, dict[bool, tuple[float, dict[str, str]]]] = WeakKeyDictionary()


def _redis_for(c: Container) -> Any:
    settings = c.settings.redis
    if settings.url is None:
        return None
    timeout = settings.socket_timeout_s
    return Redis.from_url(
        settings.url.get_secret_value(), socket_timeout=timeout, socket_connect_timeout=timeout
    )


def _schema(c: Container) -> str:
    try:
        with c.pool.connection() as conn:
            row: Any = conn.execute("select public.schema_version() as v").fetchone()
    except psycopg.errors.UndefinedFunction:
        return "behind"
    except (psycopg.Error, DbUnavailable, ConfigError):
        return "unknown"
    return "ok" if row and str(row["v"]) >= EXPECTED_SCHEMA else "behind"


def _database(c: Container) -> dict[str, str]:
    try:
        up = db_health(c.pool)
    except ConfigError:
        up = False
    return {"db": "ok" if up else "down", "schema": _schema(c) if up else "unknown"}


def _queue(c: Container, deep: bool, redis_for: Callable[[Container], Any]) -> dict[str, str]:
    client = redis_for(c)
    if client is None:
        return {}
    parts = {"redis": "down"} | ({"worker": "down"} if deep else {})
    try:
        client.ping()
        parts["redis"] = "ok"
        if deep and client.exists(BEAT_KEY):
            parts["worker"] = "ok"
    except REDIS_DOWN:
        pass
    finally:
        client.close()
    return parts


def check_health(
    c: Container,
    *,
    deep: bool,
    redis_for: Callable[[Container], Any] = _redis_for,
    now: Callable[[], float] = time.monotonic,
) -> dict[str, str]:
    cached = _cache.setdefault(c, {}).get(deep)
    if cached and now() - cached[0] < CACHE_S:
        return dict(cached[1])
    found = _database(c) | _queue(c, deep, redis_for)
    _cache[c][deep] = (now(), found)
    return dict(found)
