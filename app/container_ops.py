"""The operational parts of the Container: usage records, switches and the start guard."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

from psycopg_pool import ConnectionPool

from app.adapters.auth.memory_admin import MemoryUserAdmin
from app.adapters.auth.supabase_admin import SupabaseAdmin
from app.adapters.db.account_repo import MemoryAccountRepo, PgAccountRepo
from app.adapters.db.admin_repo import MemoryAdminRepo, PgAdminRepo
from app.adapters.db.audit_repo import MemoryAuditRepo, PgAuditRepo
from app.adapters.db.ops_repo import MemoryOpsRepo, PgOpsRepo
from app.adapters.storage.supabase_client import SupabaseClient
from app.adapters.usage.fanout import FanoutSink
from app.adapters.usage.langfuse_sink import LangfuseSink
from app.adapters.usage.memory_sink import MemoryUsageSink
from app.adapters.usage.pg_sink import PgUsageSink
from app.config.settings import AppSettings
from app.pipeline.checkpointer import CheckpointerFactory
from app.ports.account import AccountRepo
from app.ports.admin import AdminRepo
from app.ports.blob_storage import BlobStorage
from app.ports.clock import Clock
from app.ports.ops import OpsRepo
from app.ports.repositories import AuditRepo, SessionRepo
from app.ports.usage import UsageSink
from app.ports.user_admin import UserAdmin
from app.services.account_purge import PurgeDeps
from app.services.start_guard import StartGuard

CLOSE_TIMEOUT_S = 5.0


class OpsWiring:
    """Mixin: Container provides settings, the lock, the pool and the job clock."""

    settings: AppSettings
    job_clock: Clock
    _pool: ConnectionPool | None
    _lock: AbstractContextManager[Any]
    _ops: OpsRepo | None = None
    _accounts: AccountRepo | None = None
    _user_admin: UserAdmin | None = None
    _audit: AuditRepo | None = None
    _admin: AdminRepo | None = None
    _start_guard: StartGuard | None = None

    if TYPE_CHECKING:

        @property
        def pool(self) -> ConnectionPool: ...

        @property
        def storage(self) -> BlobStorage: ...

        @property
        def sessions(self) -> SessionRepo: ...

        @property
        def checkpointer(self) -> CheckpointerFactory: ...

        def _supabase_client(self) -> SupabaseClient: ...

    def _database(self) -> bool:
        return self.settings.db.dsn is not None or self._pool is not None

    @property
    def accounts(self) -> AccountRepo:
        with self._lock:
            if self._accounts is None:
                real = self._database()
                self._accounts = PgAccountRepo(lambda: self.pool) if real else MemoryAccountRepo()
            return self._accounts

    @property
    def user_admin(self) -> UserAdmin:
        with self._lock:
            if self._user_admin is None:
                real = self.settings.supabase_secret_key is not None
                self._user_admin = (
                    SupabaseAdmin(self._supabase_client()) if real else MemoryUserAdmin()
                )
            return self._user_admin

    @property
    def audit(self) -> AuditRepo:
        with self._lock:
            if self._audit is None:
                self._audit = PgAuditRepo(self.pool) if self._database() else MemoryAuditRepo()
            return self._audit

    @property
    def admin(self) -> AdminRepo:
        with self._lock:
            if self._admin is None:
                real = self._database()
                self._admin = PgAdminRepo(lambda: self.pool) if real else MemoryAdminRepo()
            return self._admin

    def purge_deps(self) -> PurgeDeps:
        return PurgeDeps(
            self.storage, self.checkpointer, self.sessions, self.user_admin, self.audit
        )

    @property
    def ops(self) -> OpsRepo:
        with self._lock:
            if self._ops is None:
                database = self._database()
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
