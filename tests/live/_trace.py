"""Counts the round trips one request makes: every exchange psycopg and redis-py start.

Only the first words of a statement are kept, never a value.
"""

import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

from psycopg import _connection_base, _cursor_base
from redis.asyncio.connection import AbstractConnection

_REPOS = "/app/adapters/"


@dataclass
class Trace:
    """(who asked, first words) in the order they were sent."""

    db: list[tuple[str, str]] = field(default_factory=list)
    redis: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _caller() -> str:
    """The repository method behind the exchange, e.g. `idempotency_repo.begin`."""
    frame: Any = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename.replace("\\", "/")
        if _REPOS in name and not name.endswith(("/pool.py", "/one_shot.py", "/errors.py")):
            method = frame.f_code.co_name
            if not method.startswith("<") and "map_" not in method:
                return f"{Path(name).stem}.{method}"
        frame = frame.f_back
    return "pool"


def _words(query: Any, count: int = 6) -> str:
    if hasattr(query, "as_bytes"):
        query = query.as_bytes(None)
    text = query.decode() if isinstance(query, bytes) else str(query)
    return " ".join(text.split()[:count]) or "(connection check)"


@contextmanager
def traced() -> Iterator[Trace]:
    trace = Trace()
    exec_command = _connection_base.BaseConnection._exec_command
    execute_send = _cursor_base.BaseCursor._execute_send
    send_packed = AbstractConnection.send_packed_command

    def command(self: Any, query: Any, *args: Any, **kw: Any) -> Any:
        with trace.lock:
            trace.db.append((_caller(), _words(query)))
        return exec_command(self, query, *args, **kw)

    def statement(self: Any, query: Any, *args: Any, **kw: Any) -> Any:
        with trace.lock:
            trace.db.append((_caller(), _words(query.query)))
        return execute_send(self, query, *args, **kw)

    async def packed(self: Any, command: Any, *args: Any, **kw: Any) -> Any:
        parts = command if isinstance(command, list) else [command]
        raw = b"".join(bytes(p) if not isinstance(p, str) else p.encode() for p in parts)
        trace.redis.append(raw.split(b"\r\n")[2].decode() if raw.startswith(b"*") else "?")
        return await send_packed(self, command, *args, **kw)

    with (
        patch.object(_connection_base.BaseConnection, "_exec_command", command),
        patch.object(_cursor_base.BaseCursor, "_execute_send", statement),
        patch.object(AbstractConnection, "send_packed_command", packed),
    ):
        yield trace
