"""Pooled connections for work that is one statement, so one round trip."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from psycopg.pq import TransactionStatus


@contextmanager
def autocommit(pool: Any) -> Iterator[Any]:
    """A pooled connection where each statement is its own transaction: no BEGIN and COMMIT
    round trips. Only for a single statement, or for statements that need not be atomic
    together. Switching the mode is local to the client and sends nothing."""
    with pool.connection() as conn:
        conn.autocommit = True
        try:
            yield conn
        finally:
            # psycopg refuses the switch on a connection a failure left broken or mid-command;
            # the pool closes those instead of handing them out again.
            if not conn.closed and conn.info.transaction_status == TransactionStatus.IDLE:
                conn.autocommit = False
