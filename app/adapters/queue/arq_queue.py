from datetime import timedelta

from arq.connections import ArqRedis
from arq.connections import RedisSettings as ArqRedisSettings
from arq.jobs import Job, JobStatus
from pydantic import SecretStr

from app.adapters.redis_common import REDIS_DOWN
from app.ports.queue import QueueUnavailable, TaskName, arq_job_id

DEFAULT_QUEUE_NAME = "arq:queue"
_LIVE = {JobStatus.queued, JobStatus.deferred, JobStatus.in_progress}


def make_arq_redis(url: SecretStr, *, queue_name: str, socket_timeout_s: float) -> ArqRedis:
    """An Arq Redis client like arq's create_pool, but with a per-command socket timeout.
    Connections are made on first use."""
    s = ArqRedisSettings.from_dsn(url.get_secret_value())
    return ArqRedis(
        host=s.host,
        port=s.port,
        db=s.database,
        username=s.username,
        password=s.password,
        ssl=s.ssl,
        socket_timeout=socket_timeout_s,
        socket_connect_timeout=socket_timeout_s,
        default_queue_name=queue_name,
        encoding="utf8",
    )


class ArqQueue:
    """JobQueue on Arq. Built like arq's create_pool, but with a per-command socket timeout."""

    def __init__(
        self,
        url: SecretStr,
        *,
        queue_name: str = DEFAULT_QUEUE_NAME,
        socket_timeout_s: float = 2.0,
    ) -> None:
        self._queue_name = queue_name
        self._redis = make_arq_redis(url, queue_name=queue_name, socket_timeout_s=socket_timeout_s)

    async def aclose(self) -> None:
        try:
            await self._redis.aclose()
        except REDIS_DOWN:
            pass

    async def enqueue(
        self, task: TaskName, job_id: str, *, enqueue_seq: int, defer_s: float = 0
    ) -> str:
        arq_id = arq_job_id(task, job_id, enqueue_seq)
        try:
            # Returns None when the id already exists: that is the dedupe, so it is a no-op.
            await self._redis.enqueue_job(
                task,
                job_id,
                enqueue_seq,
                _job_id=arq_id,
                _queue_name=self._queue_name,
                _defer_by=timedelta(seconds=defer_s) if defer_s > 0 else None,
            )
        except REDIS_DOWN as exc:
            raise QueueUnavailable(type(exc).__name__) from None
        return arq_id

    async def abort(self, arq_id: str, *, timeout_s: float = 2.0) -> bool:
        """True once the task is stopped. False after a timeout does not mean it will still run:
        the abort marker stays, so a task that has not started yet is aborted when it starts."""
        job = Job(arq_id, self._redis, _queue_name=self._queue_name)
        try:
            if await job.status() not in _LIVE:
                return False
        except REDIS_DOWN as exc:
            raise QueueUnavailable(type(exc).__name__) from None
        try:
            return await job.abort(timeout=timeout_s, poll_delay=0.1)
        except TimeoutError:
            return False  # a live job that did not stop within the budget
        except REDIS_DOWN as exc:
            raise QueueUnavailable(type(exc).__name__) from None

    async def exists(self, arq_id: str) -> bool:
        job = Job(arq_id, self._redis, _queue_name=self._queue_name)
        try:
            return await job.status() in _LIVE
        except REDIS_DOWN as exc:
            raise QueueUnavailable(type(exc).__name__) from None

    async def ping(self) -> None:
        try:
            await self._redis.ping()
        except REDIS_DOWN as exc:
            raise QueueUnavailable(type(exc).__name__) from None
