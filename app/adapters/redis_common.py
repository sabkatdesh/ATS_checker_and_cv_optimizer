"""Shared Redis plumbing: which errors mean "backend down" and how clients are built.

The URL is a SecretStr and is never logged or put into an exception message.
"""

from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError

# redis ConnectionError/TimeoutError derive from RedisError; builtin ones from OSError.
REDIS_DOWN: tuple[type[BaseException], ...] = (RedisError, OSError, TimeoutError)


def build_client(url: SecretStr, socket_timeout_s: float) -> Redis:
    return Redis.from_url(
        url.get_secret_value(),
        socket_timeout=socket_timeout_s,
        socket_connect_timeout=socket_timeout_s,
    )
