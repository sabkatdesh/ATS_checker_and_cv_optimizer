"""The operational parts of the Container: usage records, switches and the start guard."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

from psycopg_pool import ConnectionPool

from app.adapters.db.ops_repo import MemoryOpsRepo, PgOpsRepo
from app.adapters.usage.fanout import FanoutSink
from app.adapters.usage.langfuse_sink import LangfuseSink
from app.adapters.usage.memory_sink import MemoryUsageSink
from app.adapters.usage.pg_sink import PgUsageSink
from app.config.settings import AppSettings
from app.ports.clock import Clock
from app.ports.ops import OpsRepo
from app.ports.usage import UsageSink
from app.services.start_guard import StartGuard

CLOSE_TIMEOUT_S = 5.0


class OpsWiring:
    """Mixin: Container provides settings, the lock, the pool and the job clock."""

    settings: AppSettings
    job_clock: Clock
    _pool: ConnectionPool | None
    _lock: AbstractContextManager[Any]
    _ops: OpsRepo | None = None
    _start_guard: StartGuard | None = None

    if TYPE_CHECKING:

        @property
        def pool(self) -> ConnectionPool: ...

    @property
    def ops(self) -> OpsRepo:
        with self._lock:
            if self._ops is None:
                database = self.settings.db.dsn is not None or self._pool is not None
                self._ops = PgOpsRepo(lambda: self.pool) if database else MemoryOpsRepo()
            return self._ops

    @property
    def start_guard(self) -> StartGuard:
        with self._lock:
            if self._start_guard is None:
                zone = self.settings.limits.day_timezone
                self._start_guard = StartGuard(self.ops, self.settings.ops, self.job_clock, zone)
            return self._start_guard


def build_usage_sink(settings: AppSettings, pool: Callable[[], ConnectionPool]) -> UsageSink:
    if settings.db.dsn is None:
        return MemoryUsageSink()
    database = PgUsageSink(pool)
    lf = settings.langfuse
    if not (lf.host and lf.project_id and lf.secret_key):
        return database
    return FanoutSink([database, LangfuseSink(lf)])
