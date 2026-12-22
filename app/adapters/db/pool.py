"""Sync psycopg pool for the app_backend role. Opened lazily; never logs the DSN."""

import selectors
import time
from collections.abc import Callable
from weakref import WeakKeyDictionary

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config.db_settings import DbSettings
from app.config.settings import ConfigError

APPLICATION_NAME = "cv-api"
HEALTH_TIMEOUT_S = 3.0
FRESH_S = 30.0  # shorter than the idle cut-off of any proxy on the way
TRANSACTION_POOLER_PORT = "6543"
_TRANSACTION_POOLER = (
    "DB__DSN must use the Supabase session pooler (port 5432); "
    "the transaction pooler (port 6543) is not supported"
)


def _reject_transaction_pooler(dsn: str) -> None:
    """Transaction mode drops per-connection settings and breaks prepared statements."""
    try:
        port = str(conninfo_to_dict(dsn).get("port") or "")
    except psycopg.ProgrammingError:
        raise ConfigError("DB__DSN is not a valid connection string") from None
    if TRANSACTION_POOLER_PORT in port.split(","):
        raise ConfigError(_TRANSACTION_POOLER)


def _has_unread_input(conn: psycopg.Connection) -> bool:
    """Input on an idle connection means the server spoke unasked, mostly to end it."""
    with selectors.DefaultSelector() as selector:
        selector.register(conn.fileno(), selectors.EVENT_READ)
        return bool(selector.select(timeout=0))


class FreshnessCheck:
    """The pool's own check costs a round trip on every checkout. A connection used moments ago
    is only asked locally whether the server closed it; any other one gets the full check."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._returned_at: WeakKeyDictionary[psycopg.Connection, float] = WeakKeyDictionary()

    def note_return(self, conn: psycopg.Connection) -> None:
        self._returned_at[conn] = self._now()

    def check(self, conn: psycopg.Connection) -> None:
        returned_at = self._returned_at.get(conn)
        fresh = returned_at is not None and self._now() - returned_at < FRESH_S
        if not fresh or _has_unread_input(conn):
            ConnectionPool.check_connection(conn)


def make_pool(s: DbSettings) -> ConnectionPool:
    if s.dsn is None:
        raise ValueError("DbSettings.dsn is required")
    _reject_transaction_pooler(s.dsn.get_secret_value())
    statement_timeout_ms = int(s.statement_timeout_ms)
    freshness = FreshnessCheck()

    def configure(conn: psycopg.Connection) -> None:
        conn.execute(
            "select set_config('statement_timeout', %s, false)", (str(statement_timeout_ms),)
        )
        conn.commit()

    return ConnectionPool(
        conninfo=s.dsn.get_secret_value(),
        min_size=1,
        max_size=s.pool_max,
        timeout=s.connect_timeout_s,
        open=False,
        configure=configure,
        check=freshness.check,
        reset=freshness.note_return,
        name=APPLICATION_NAME,
        kwargs={
            "row_factory": dict_row,
            # Safe behind any pooler; also avoids stale server-side statements on reconnect.
            "prepare_threshold": None,
            "application_name": APPLICATION_NAME,
            "connect_timeout": max(1, int(s.connect_timeout_s)),
        },
    )


def db_health(pool: ConnectionPool) -> bool:
    try:
        with pool.connection(timeout=HEALTH_TIMEOUT_S) as conn:
            conn.execute("select 1")
        return True
    except Exception:
        return False
