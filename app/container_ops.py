"""Builds the operational parts of the Container: where usage records go."""

from collections.abc import Callable

from psycopg_pool import ConnectionPool

from app.adapters.usage.fanout import FanoutSink
from app.adapters.usage.langfuse_sink import LangfuseSink
from app.adapters.usage.memory_sink import MemoryUsageSink
from app.adapters.usage.pg_sink import PgUsageSink
from app.config.settings import AppSettings
from app.ports.usage import UsageSink

CLOSE_TIMEOUT_S = 5.0


def build_usage_sink(settings: AppSettings, pool: Callable[[], ConnectionPool]) -> UsageSink:
    if settings.db.dsn is None:
        return MemoryUsageSink()
    database = PgUsageSink(pool)
    lf = settings.langfuse
    if not (lf.host and lf.project_id and lf.secret_key):
        return database
    return FanoutSink([database, LangfuseSink(lf)])
