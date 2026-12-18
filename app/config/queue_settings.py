"""Redis and job-queue settings (env prefixes REDIS__, QUEUE__). Times are seconds unless named."""

from pydantic import BaseModel, SecretStr


class RedisSettings(BaseModel):
    url: SecretStr | None = None
    socket_timeout_s: float = 2.0


class QueueSettings(BaseModel):
    poll_delay_s: float = 0.5
    max_jobs: int = 2
    job_timeout_s: int = 1200
    heartbeat_s: int = 15
    stale_after_s: int = 90
    reaper_every_s: int = 60
    queued_reenqueue_after_s: int = 600
    queued_fail_after_s: int = 1200
    cancel_watch_s: float = 1.0
    cancel_db_poll_s: float = 5.0
    cancel_key_ttl_s: int = 86400
    cancel_grace_s: int = 30
    cancelling_force_after_s: int = 120
    render_timeout_s: int = 60
    shutdown_grace_s: int = 25
    gap_expiry_h: int = 48
    max_attempts: int = 2
    events_retention_d: int = 7
    import_result_ttl_h: int = 24
    sse_ping_s: int = 15
    sse_cap_s: int = 1800
    sse_buffer: int = 256
