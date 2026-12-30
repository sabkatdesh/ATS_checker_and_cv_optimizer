"""A complete, made-up set of deployed settings. Tests change one thing at a time."""

from typing import Any

DSN = "postgresql://app_backend.abcd:dsn-marker@pooler.example.com:5432/postgres?sslmode=require"


def deployed(env: str = "prod", **changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "env": env,
        "db": {"dsn": DSN},
        "auth": {"supabase_url": "https://abcd.supabase.co"},
        "SUPABASE_SECRET_KEY": "secret-marker",
        "api": {"cors_origins": ["https://app.example.com"], "client_ip_header": "X-Real-IP"},
        "bonus": {"hash_pepper": "pepper-marker-" + "x" * 30},
        "obs": {"release": "a" * 40},
        "queue": {"sse_cap_s": 840},
        "redis": {"url": "redis://redis.internal:6379/0"},
        "llm": {"default_provider": "fake" if env == "staging" else None},
        "sentry_dsn": "https://key@sentry.example/1" if env == "prod" else None,
    }
    return values | changes
