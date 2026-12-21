"""API-wide request limit: per verified user, otherwise per client IP (LimitSettings).

Only a token that verifies earns a user bucket; a missing, bad or unverifiable one counts
against the IP. The verified user is kept for the route (deps.require_user), so a token is
checked once per request. Health checks, the long-lived SSE stream and the payment webhooks (the
provider's signature guards those, and all its calls come from a few addresses) are not counted.
When the limiter is unreachable every request passes, with one warning a minute; for the next
few seconds it is not asked at all, so a hanging Redis does not delay each request.
"""

import asyncio
import re
import time
from collections.abc import Callable

import structlog
from starlette.requests import HTTPConnection, Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.client_ip import client_ip
from app.api.deps import bearer_token, verified_user
from app.api.errors import AppError, problem_response
from app.config.settings import AppSettings
from app.domain.credits.bonus import normalize_ip
from app.ports.auth import VerifiedUser
from app.ports.rate_limit import LimiterUnavailable, RateDecision, RateLimiter

_log = structlog.get_logger("http")
WINDOW_S = 60
_WARN_EVERY_S = 60
_BACK_OFF_S = 5
_EXCLUDED = re.compile(r"/health(/.*)?|/jobs/[^/]+/events|/payments/[^/]+/webhook")


def warn_if_one_ip_bucket(settings: AppSettings) -> None:
    """Deployed behind a proxy with no way to tell its clients apart, everyone who is not
    signed in shares the proxy's bucket. Only a warning: the socket peer may be right."""
    api = settings.api
    if settings.env not in ("staging", "prod"):
        return
    if api.trusted_proxy_hops == 0 and not api.client_ip_header:
        _log.warning("ratelimit.client_ip_unknown", env=settings.env)


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        limiter: RateLimiter,
        settings: AppSettings,
        *,
        verify: Callable[[str], VerifiedUser],
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self._limiter = limiter
        self._limits = settings.limits
        self._api = settings.api
        self._verify = verify
        self._now = now
        self._warned_at: float | None = None
        self._skip_until: float | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _EXCLUDED.fullmatch(scope["path"]):
            await self.app(scope, receive, send)
            return
        conn = HTTPConnection(scope)
        token = bearer_token(conn.headers.get("authorization"))
        user = await self._user(token) if token is not None else None
        decision = await self._hit(conn, user)
        if not decision.allowed:
            error = AppError(
                "RATE_LIMITED",
                429,
                "Too many requests",
                "Too many requests. Please slow down.",
                retry_after=decision.retry_after_s,
            )
            await problem_response(Request(scope), error)(scope, receive, send)
            return
        kept = verified_user.set((token, user) if token is not None and user is not None else None)
        try:
            await self.app(scope, receive, send)
        finally:
            verified_user.reset(kept)

    async def _user(self, token: str) -> VerifiedUser | None:
        """None when the token cannot be verified; the route then answers 401 or 503."""
        try:
            return await asyncio.to_thread(self._verify, token)
        except Exception:  # require_user maps each failure; here it only means "not known"
            return None

    async def _hit(self, conn: HTTPConnection, user: VerifiedUser | None) -> RateDecision:
        if self._skip_until is not None and self._now() < self._skip_until:
            return self._pass_unlimited()
        if user is not None:
            bucket, limit = f"api:user:{user.user_id}", self._limits.api_per_min_user
        else:
            ip = client_ip(conn, self._api.trusted_proxy_hops, self._api.client_ip_header)
            bucket, limit = f"api:ip:{normalize_ip(ip)}", self._limits.unauth_per_min_ip
        try:
            return await self._limiter.hit(bucket, limit, WINDOW_S)
        except LimiterUnavailable:
            self._skip_until = self._now() + _BACK_OFF_S
            return self._pass_unlimited()

    def _pass_unlimited(self) -> RateDecision:
        now = self._now()
        if self._warned_at is None or now - self._warned_at >= _WARN_EVERY_S:
            self._warned_at = now
            _log.warning("ratelimit.unavailable")
        return RateDecision(allowed=True, retry_after_s=0)
