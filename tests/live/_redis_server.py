"""Stopping and starting the dev Redis server (WSL Ubuntu, port 6380)."""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager

import redis

from tests.live._env import REDIS_APP_URL
from tests.live._procs import until


def _service(action: str) -> None:
    cmd = ["wsl", "-d", "Ubuntu", "--", "sudo", "-n", "service", "redis-server", action]
    done = subprocess.run(cmd, capture_output=True, timeout=60, check=False)  # noqa: S603, S607
    assert done.returncode == 0, f"redis-server {action} failed ({done.returncode})"


def _answers() -> bool:
    client = redis.Redis.from_url(REDIS_APP_URL, socket_connect_timeout=1, socket_timeout=1)
    try:
        return bool(client.ping())
    except redis.RedisError:
        return False
    finally:
        client.close()


def restart_and_flush() -> None:
    """A Redis that came back empty: queue, flags and subscriptions are gone."""
    _service("restart")
    until(_answers, 30, "Redis after its restart")
    client = redis.Redis.from_url(REDIS_APP_URL)
    client.flushdb()
    client.close()


@contextmanager
def redis_stopped() -> Iterator[None]:
    _service("stop")
    try:
        until(lambda: not _answers(), 30, "Redis to stop")
        yield
    finally:
        _service("start")
        until(_answers, 30, "Redis after its start")
