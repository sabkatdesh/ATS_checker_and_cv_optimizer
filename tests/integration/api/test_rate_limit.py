"""The API-wide limit: per verified user, else per client IP; fails open without Redis."""

import json
import uuid
from io import StringIO
from types import SimpleNamespace

import pytest
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.api.rate_limit import RateLimitMiddleware
from app.config.credit_settings import LimitSettings
from app.config.settings import ApiSettings, AppSettings
from app.container import Container
from app.main import create_app
from app.ports.auth import AuthUnavailable
from app.ports.rate_limit import LimiterUnavailable, RateDecision
from tests.fakes.backend import FakeBackend, auth_header
from tests.fakes.fake_auth import TOKEN_B
from tests.fakes.frozen_clock import FrozenClock

ORIGIN = "http://localhost:5173"


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend(clock=FrozenClock())


def _app(backend: FakeBackend, hops: int = 0, **limits) -> tuple[TestClient, Container]:
    settings = AppSettings(
        _env_file=None,
        env="test",
        api=ApiSettings(trusted_proxy_hops=hops),
        limits=LimitSettings(**limits),
    )
    c = Container(settings, **backend.repos(), pipeline=backend.pipeline, llm=backend.llm)
    return TestClient(create_app(c), raise_server_exceptions=False), c


def _get(tc, headers=None, path="/profile"):
    return tc.get(path, headers=headers or {})


def test_user_limit_120_then_429_retry_after(backend):
    tc, _ = _app(backend)
    codes = {_get(tc, auth_header()).status_code for _ in range(120)}
    assert codes == {200}
    backend.clock.advance(20)
    refused = _get(tc, auth_header() | {"Origin": ORIGIN})
    assert refused.status_code == 429
    assert refused.headers["content-type"] == "application/problem+json"
    body = refused.json()
    assert (body["code"], body["status"], body["retry_after"]) == ("RATE_LIMITED", 429, 40)
    assert refused.headers["Retry-After"] == "40"
    assert body["request_id"] == refused.headers["x-request-id"]
    assert refused.headers["access-control-allow-origin"] == ORIGIN  # a browser can read it
    assert _get(tc, auth_header(TOKEN_B)).status_code == 200  # another user's bucket
    backend.clock.advance(40)
    assert _get(tc, auth_header()).status_code == 200


def test_ip_limit_30_unauthenticated(backend):
    tc, _ = _app(backend)
    # Unverified tokens never get a bucket of their own, however many are tried.
    codes = [_get(tc, auth_header(f"forged-{i}") if i % 2 else None).status_code for i in range(30)]
    assert codes == [401] * 30
    refused = _get(tc, auth_header("forged-new"))
    assert (refused.status_code, refused.json()["code"]) == (429, "RATE_LIMITED")
    assert _get(tc, auth_header()).status_code == 200  # a signed-in user on the same IP


def test_ip_comes_from_the_trusted_hops_only(backend):
    tc, _ = _app(backend, hops=1, unauth_per_min_ip=1)
    assert _get(tc, {"X-Forwarded-For": "6.6.6.6, 1.1.1.1"}).status_code == 401
    forged = _get(tc, {"X-Forwarded-For": "7.7.7.7, 1.1.1.1"})  # only the left part changed
    assert forged.status_code == 429
    assert _get(tc, {"X-Forwarded-For": "6.6.6.6, 2.2.2.2"}).status_code == 401


def test_forwarded_header_is_ignored_without_trusted_hops(backend):
    tc, _ = _app(backend, unauth_per_min_ip=1)
    assert _get(tc, {"X-Forwarded-For": "1.1.1.1"}).status_code == 401
    assert _get(tc, {"X-Forwarded-For": "2.2.2.2"}).status_code == 429


def test_limiter_down_fails_open(backend):
    tc, c = _app(backend, api_per_min_user=1, unauth_per_min_ip=1)
    c.limiter.down = True
    with capture_logs() as logs:
        assert [_get(tc, auth_header()).status_code for _ in range(5)] == [200] * 5
        assert _get(tc).status_code == 401
    assert [e["event"] for e in logs].count("ratelimit.unavailable") == 1


def test_limiter_down_warns_once_a_minute(backend):
    now = [1000.0]
    _, c = _app(backend)
    c.limiter.down = True
    app = RateLimitMiddleware(
        PlainTextResponse("ok"),
        c.limiter,
        c.settings,
        verify=lambda token: c.auth.verify(token),
        now=lambda: now[0],
    )
    tc = TestClient(app)
    warned = []
    for at in (1000.0, 1059.0, 1060.0):
        now[0] = at
        with capture_logs() as logs:
            assert tc.get("/profile").status_code == 200
        warned.append([e["log_level"] for e in logs])
    assert warned == [["warning"], [], ["warning"]]


def test_an_unreachable_limiter_is_left_alone_for_a_few_seconds(backend):
    """Each try against a hanging Redis costs its socket timeout."""
    now, asked = [1000.0], []
    _, c = _app(backend)

    class Hanging:
        down = True

        async def hit(self, bucket, limit, window_s):
            asked.append(now[0])
            if self.down:
                raise LimiterUnavailable("TimeoutError")
            return RateDecision(allowed=False, retry_after_s=7)

    limiter = Hanging()
    app = RateLimitMiddleware(
        PlainTextResponse("ok"),
        limiter,
        c.settings,
        verify=lambda token: c.auth.verify(token),
        now=lambda: now[0],
    )
    tc = TestClient(app)
    for at in (1000.0, 1000.1, 1004.9, 1005.0, 1009.0):
        now[0] = at
        assert tc.get("/profile").status_code == 200
    assert asked == [1000.0, 1005.0]
    limiter.down, now[0] = False, 1010.0
    assert [tc.get("/profile").status_code for _ in range(2)] == [429, 429]  # back in force
    assert asked == [1000.0, 1005.0, 1010.0, 1010.0]


def test_ipv6_clients_share_a_bucket_per_64(backend):
    """One subscriber gets a whole /64, so single addresses would be endless buckets."""
    tc, _ = _app(backend, hops=1, unauth_per_min_ip=1)

    def status(ip: str) -> int:
        return _get(tc, {"X-Forwarded-For": ip}).status_code

    assert status("2001:db8:1:2::1") == 401
    assert status("2001:db8:1:2:ffff::9") == 429
    assert status("2001:db8:1:3::1") == 401
    assert status("::ffff:1.1.1.1") == 401  # IPv4-mapped is that IPv4 address
    assert status("1.1.1.1") == 429
    assert status("1.1.1.2") == 401


def test_payment_webhooks_are_not_rate_limited(backend):
    """The provider sends every customer's events from a few addresses, and signs them."""
    tc, _ = _app(backend, unauth_per_min_ip=1)
    path = "/payments/fake/webhook"
    codes = [tc.post(path, content=b"{}").status_code for _ in range(5)]
    assert codes == [404] * 5  # the route's own answer: payments are not live here
    assert _get(tc).status_code == 401  # and the bucket is untouched
    assert tc.post("/payments/fake/webhook/x", content=b"{}").status_code == 429


@pytest.mark.parametrize(
    ("env", "api", "warned"),
    [
        ("prod", {}, True),
        ("staging", {}, True),
        ("prod", {"trusted_proxy_hops": 1}, False),
        ("prod", {"client_ip_header": "CF-Connecting-IP"}, False),
        ("dev", {}, False),
    ],
)
def test_boot_warns_when_anonymous_clients_cannot_be_told_apart(
    backend, monkeypatch, env, api, warned
):
    log = StringIO()  # create_app sets the real logging up, on this module's stderr
    monkeypatch.setattr("app.observability.logging.sys", SimpleNamespace(stderr=log))
    settings = AppSettings(
        _env_file=None,
        env=env,
        api=ApiSettings(cors_origins=["https://cv.example"], **api),
        redis={"url": "redis://127.0.0.1:1/0"},
    )
    c = Container(settings, **backend.repos(), pipeline=backend.pipeline, llm=backend.llm)
    create_app(c)
    logs = [json.loads(line) for line in log.getvalue().splitlines()]
    found = [e["level"] for e in logs if e["event"] == "ratelimit.client_ip_unknown"]
    assert found == (["warning"] if warned else [])


def test_health_is_not_rate_limited(backend):
    tc, _ = _app(backend, unauth_per_min_ip=1)
    assert [_get(tc, path="/health").status_code for _ in range(5)] == [200] * 5


def test_sse_not_rate_limited(backend):
    tc, _ = _app(backend, api_per_min_user=1, unauth_per_min_ip=1)
    path = f"/jobs/{uuid.uuid4()}/events"
    # The route itself answers every time (no such job; no token), never the limiter.
    assert [_get(tc, auth_header(), path).status_code for _ in range(5)] == [404] * 5
    assert [_get(tc, path=path).status_code for _ in range(5)] == [401] * 5
    assert _get(tc, auth_header()).status_code == 200  # and the bucket is untouched
    assert _get(tc, auth_header(), f"/jobs/{uuid.uuid4()}").status_code == 429


def test_preflight_is_not_counted(backend):
    tc, _ = _app(backend, unauth_per_min_ip=1)
    headers = {"Origin": ORIGIN, "Access-Control-Request-Method": "GET"}
    assert [tc.options("/profile", headers=headers).status_code for _ in range(5)] == [200] * 5


def test_the_token_is_verified_once_per_request(backend, monkeypatch):
    calls = []
    verify = backend.auth.verify
    monkeypatch.setattr(backend.auth, "verify", lambda t: calls.append(t) or verify(t))
    tc, _ = _app(backend)
    assert _get(tc, auth_header()).status_code == 200  # a sync route (threadpool)
    assert _get(tc, auth_header(), f"/jobs/{uuid.uuid4()}").status_code == 404  # an async one
    assert len(calls) == 2


def test_auth_outage_still_answers_503(backend, monkeypatch):
    def down(token: str):
        raise AuthUnavailable("jwks")

    monkeypatch.setattr(backend.auth, "verify", down)
    tc, _ = _app(backend)
    assert _get(tc, auth_header()).status_code == 503
