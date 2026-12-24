"""Job runtime wiring for Container: queue, jobs and events repositories, bus, limiter, clock.

With REDIS__URL the queue, bus and limiter are the Redis adapters; without it they are the
in-process ones (tests and local runs without a worker). The repositories use the shared pool.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

from app.adapters.clock import SystemClock
from app.adapters.db.job_events_repo import PgJobEventsRepo
from app.adapters.db.jobs_repo import PgJobsRepo
from app.adapters.db.letter_start_repo import PgLetterStartRepo
from app.adapters.progress.memory_bus import MemoryBus
from app.adapters.progress.redis_bus import RedisBus
from app.adapters.queue.arq_queue import ArqQueue
from app.adapters.queue.memory_queue import MemoryQueue
from app.adapters.ratelimit.memory_limiter import MemoryLimiter
from app.adapters.ratelimit.redis_limiter import RedisLimiter
from app.config.settings import AppSettings
from app.ports.clock import Clock
from app.ports.credits import LetterStartRepo
from app.ports.jobs import JobEventsRepo, JobsRepo
from app.ports.progress import ProgressBus
from app.ports.queue import JobQueue
from app.ports.rate_limit import RateLimiter
from app.ports.rendering import CoverLetterRenderer, CvPdfRenderer
from app.rendering.pooled import PooledCoverLetterRenderer, PooledPdfRenderer
from app.rendering.process_pool import RenderPool

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool

_log = structlog.get_logger("jobs")


@dataclass(frozen=True)
class JobPorts:
    """Overrides for the job runtime; None means the configured default."""

    queue: JobQueue | None = None
    jobs: JobsRepo | None = None
    job_events: JobEventsRepo | None = None
    bus: ProgressBus | None = None
    limiter: RateLimiter | None = None
    clock: Clock | None = None
    render_pool: RenderPool | None = None  # set by the worker; None renders in process
    letter_start: LetterStartRepo | None = None


class JobsWiring:
    """Mixin: Container provides settings, the lock and the pool."""

    settings: AppSettings
    _lock: AbstractContextManager[Any]

    if TYPE_CHECKING:

        @property
        def pool(self) -> "ConnectionPool": ...

    def _init_jobs(self, ports: JobPorts | None) -> None:
        p = ports or JobPorts()
        # Not the credits `clock` callable: job code takes the Clock port (FrozenClock in tests).
        self.job_clock: Clock = p.clock or SystemClock()
        self._queue, self._jobs, self._job_events = p.queue, p.jobs, p.job_events
        self._bus, self._limiter = p.bus, p.limiter
        self._render_pool = p.render_pool
        self._letter_start = p.letter_start

    @property
    def queue(self) -> JobQueue:
        with self._lock:
            if self._queue is None:
                redis = self.settings.redis
                if redis.url is None:  # settings refuse this in staging and prod
                    _log.warning("queue.in_process", reason="no REDIS__URL; jobs never run")
                    self._queue = MemoryQueue(self.job_clock)
                else:
                    self._queue = ArqQueue(redis.url, socket_timeout_s=redis.socket_timeout_s)
            return self._queue

    @property
    def bus(self) -> ProgressBus:
        with self._lock:
            if self._bus is None:
                redis = self.settings.redis
                if redis.url is None:
                    self._bus = MemoryBus(self.job_clock)
                else:
                    self._bus = RedisBus(redis.url, socket_timeout_s=redis.socket_timeout_s)
            return self._bus

    @property
    def limiter(self) -> RateLimiter:
        with self._lock:
            if self._limiter is None:
                redis = self.settings.redis
                if redis.url is None:
                    self._limiter = MemoryLimiter(self.job_clock)
                else:
                    self._limiter = RedisLimiter(redis.url, socket_timeout_s=redis.socket_timeout_s)
            return self._limiter

    @property
    def jobs(self) -> JobsRepo:
        with self._lock:
            if self._jobs is None:
                self._jobs = PgJobsRepo(self.pool)
            return self._jobs

    @property
    def letter_start(self) -> LetterStartRepo:
        with self._lock:
            if self._letter_start is None:
                self._letter_start = PgLetterStartRepo(self.pool)
            return self._letter_start

    @property
    def job_events(self) -> JobEventsRepo:
        with self._lock:
            if self._job_events is None:
                self._job_events = PgJobEventsRepo(self.pool)
            return self._job_events

    async def aclose_job_clients(self) -> None:
        """Close the Redis clients that were built; never opens one."""
        for name, client in (
            ("queue", self._queue),
            ("bus", self._bus),
            ("limiter", self._limiter),
        ):
            close = getattr(client, "aclose", None)
            if close is None:
                continue
            try:
                await close()
            except Exception as exc:
                _log.warning("jobs.close_failed", client=name, error_type=type(exc).__name__)

    def pooled_pdf(self, factory: Callable[[], CvPdfRenderer]) -> CvPdfRenderer:
        """The CV renderer: through the kill-able pool when one is set, else the factory's."""
        if self._render_pool is None:
            return factory()
        return PooledPdfRenderer(self._render_pool)

    def pooled_cover_letter(
        self, factory: Callable[[], CoverLetterRenderer]
    ) -> CoverLetterRenderer:
        if self._render_pool is None:
            return factory()
        return PooledCoverLetterRenderer(self._render_pool)
