from app.config.settings import AppSettings, load_settings

_SPEC = {
    "poll_delay_s": 0.5,
    "max_jobs": 2,
    "job_timeout_s": 1200,
    "heartbeat_s": 15,
    "stale_after_s": 90,
    "reaper_every_s": 60,
    "queued_reenqueue_after_s": 600,
    "queued_fail_after_s": 1200,
    "cancel_watch_s": 1.0,
    "cancel_db_poll_s": 5.0,
    "cancel_key_ttl_s": 86400,
    "cancel_grace_s": 30,
    "cancelling_force_after_s": 120,
    "render_timeout_s": 60,
    "shutdown_grace_s": 25,
    "gap_expiry_h": 48,
    "max_attempts": 2,
    "events_retention_d": 7,
    "import_result_ttl_h": 24,
    "sse_ping_s": 15,
    "sse_cap_s": 1800,
    "sse_buffer": 256,
}


def test_queue_defaults_match_spec():
    q = AppSettings(_env_file=None).queue
    for name, value in _SPEC.items():
        assert getattr(q, name) == value, name
    assert set(q.model_dump()) == set(_SPEC)


def test_redis_defaults():
    r = AppSettings(_env_file=None).redis
    assert r.url is None
    assert r.socket_timeout_s == 2.0


def test_redis_url_is_secret(monkeypatch):
    monkeypatch.setenv("REDIS__URL", "redis://user:hunter2@cache.example:6380/0")
    s = load_settings(_env_file=None)
    assert s.redis.url.get_secret_value().endswith("/0")
    assert "hunter2" not in repr(s)
    assert "cache.example" not in repr(s)


def test_limits_defaults():
    lim = AppSettings(_env_file=None).limits
    assert (
        lim.concurrency_never_paid,
        lim.concurrency_paid,
        lim.job_creations_per_hour,
        lim.api_per_min_user,
        lim.unauth_per_min_ip,
    ) == (1, 2, 10, 120, 30)


def test_env_override_queue__heartbeat_s(monkeypatch):
    monkeypatch.setenv("QUEUE__HEARTBEAT_S", "7")
    assert load_settings(_env_file=None).queue.heartbeat_s == 7
