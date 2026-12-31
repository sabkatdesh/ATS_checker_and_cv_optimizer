"""What must be true before staging or production may start.

Every message names a setting and a rule, never a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

if TYPE_CHECKING:
    from app.config.settings import AppSettings

DEPLOYED = ("staging", "prod")
SSE_CAP_MAX_S = 840  # Railway closes a request at 15 minutes
PEPPER_MIN = 32


def _dsn_problem(dsn: str) -> str | None:
    parts = urlsplit(dsn)
    if parts.port != 5432:
        return "DB__DSN: must use the session pooler on port 5432"
    if parse_qs(parts.query).get("sslmode", [""])[0] not in ("require", "verify-full"):
        return "DB__DSN: must set sslmode=require or verify-full"
    if (parts.username or "").split(".")[0] == "postgres":
        return "DB__DSN: must not connect as postgres"
    return None


def _data_problems(s: AppSettings) -> list[str | None]:
    url = s.supabase_url or ""
    return [
        _dsn_problem(s.db.dsn.get_secret_value()) if s.db.dsn else "DB__DSN: required",
        None if url.startswith("https://") else "AUTH__SUPABASE_URL: required, https only",
        None if s.supabase_secret_key else "SUPABASE_SECRET_KEY: required",
    ]


def _edge_problems(s: AppSettings) -> list[str | None]:
    pepper = s.bonus.hash_pepper.get_secret_value() if s.bonus.hash_pepper else ""
    https = all(o.startswith("https://") for o in s.api.cors_origins)
    client_ip = s.api.client_ip_header or s.api.trusted_proxy_hops
    return [
        None if https else "API__CORS_ORIGINS: every origin must be https",
        None if client_ip else "API__CLIENT_IP_HEADER: set it, or API__TRUSTED_PROXY_HOPS",
        None
        if len(pepper) >= PEPPER_MIN
        else f"BONUS__HASH_PEPPER: at least {PEPPER_MIN} characters",
        None if s.obs.release else "OBS__RELEASE: required",
        None
        if s.queue.sse_cap_s <= SSE_CAP_MAX_S
        else f"QUEUE__SSE_CAP_S: at most {SSE_CAP_MAX_S}",
    ]


def _service_problems(s: AppSettings) -> list[str | None]:
    fake = s.llm.default_provider == "fake"
    model_ok = fake if s.env == "staging" else not fake
    rule = "must be fake on staging" if s.env == "staging" else "must not be fake in prod"
    return [
        None if model_ok else f"LLM__DEFAULT_PROVIDER: {rule}",
        "SENTRY_DSN: required in prod" if s.env == "prod" and not s.sentry_dsn else None,
        None if s.payments.provider == "null" else "PAYMENTS__PROVIDER: must be null",
        "PAYMENTS__BUY_CREDITS_LIVE: must be false" if s.payments.buy_credits_live else None,
    ]


def deploy_problems(s: AppSettings) -> list[str]:
    if s.env not in DEPLOYED:
        return []
    found = _data_problems(s) + _edge_problems(s) + _service_problems(s)
    return [p for p in found if p]


def worker_problems(s: AppSettings, environ: Mapping[str, str]) -> list[str]:
    """Only the worker calls the model, so only it needs the model keys."""
    if s.env != "prod":
        return []
    names = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
    return [f"{n}: required for the worker" for n in names if not environ.get(n)]
