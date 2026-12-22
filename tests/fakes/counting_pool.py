"""A pool that counts round trips as psycopg makes them, for the round trip budgets.

One per statement; outside autocommit also a BEGIN before the first statement and a COMMIT (or
ROLLBACK) after the last. Not counted: the pool's check of a connection that sat idle.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from psycopg.pq import TransactionStatus

Answer = Callable[[str, Any], dict[str, Any] | None]


class _Info:
    transaction_status = TransactionStatus.IDLE


class _Cursor:
    rowcount = 1

    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def fetchone(self) -> dict[str, Any] | None:
        return self._row

    def fetchall(self) -> list[dict[str, Any]]:
        return [] if self._row is None else [self._row]


class _Connection:
    closed = False
    info = _Info()

    def __init__(self, trips: list[str], answer: Answer) -> None:
        self._trips, self._answer = trips, answer
        self.autocommit = False
        self._open = False

    def _begin(self) -> None:
        if not self._open:
            self._trips.append("BEGIN")
            self._open = True

    def end(self, how: str) -> None:
        if self._open:
            self._trips.append(how)
            self._open = False

    def execute(self, sql: str, params: Any = None) -> _Cursor:
        if not self.autocommit:
            self._begin()
        self._trips.append(" ".join(sql.split()))
        return _Cursor(self._answer(sql, params))

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._begin()
        try:
            yield
        except BaseException:
            self.end("ROLLBACK")
            raise
        self.end("COMMIT")


class CountingPool:
    def __init__(self, answer: Answer) -> None:
        self._answer = answer
        self.trips: list[str] = []

    @contextmanager
    def connection(self, timeout: float | None = None) -> Iterator[_Connection]:
        conn = _Connection(self.trips, self._answer)
        try:
            yield conn
        except BaseException:
            conn.end("ROLLBACK")
            raise
        conn.end("COMMIT")
