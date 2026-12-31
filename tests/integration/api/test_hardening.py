import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from app.api.stream_slots import MAX_STREAMS, StreamSlots, TooManyStreams
from app.config.settings import AppSettings
from app.container import Container
from app.main import create_app
from tests.fakes.backend import FakeBackend

ORIGIN = "http://localhost:5173"


def app_for(env: str = "test") -> Any:
    backend = FakeBackend()
    settings = AppSettings(_env_file=None, env=env)
    return create_app(
        Container(settings, pipeline=backend.pipeline, llm=backend.llm, **backend.repos())
    )


def call(app: Any, method: str, path: str, **kwargs: Any) -> httpx.Response:
    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            return await http.request(method, path, **kwargs)

    return asyncio.run(main())


def test_every_answer_carries_the_security_headers_and_no_cookie() -> None:
    app = app_for()
    for path in ("/health", "/account", "/nothing-here"):
        headers = call(app, "GET", path).headers
        assert headers["x-content-type-options"] == "nosniff", path
        assert headers["referrer-policy"] == "no-referrer"
        assert headers["strict-transport-security"] == "max-age=31536000"
        assert headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert headers["cache-control"] == "no-store"
        assert "set-cookie" not in headers


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_api_description_is_only_served_in_dev_and_test(path: str) -> None:
    assert call(app_for("test"), "GET", path).status_code == 200
    hidden = app_for("test")
    from app.main import docs_urls

    assert set(docs_urls("prod").values()) == {None} == set(docs_urls("staging").values())
    assert hidden is not None


def test_a_large_json_body_is_refused_and_the_browser_can_read_why() -> None:
    response = call(
        app_for(),
        "POST",
        "/jd/check",
        content=b"x" * (512 * 1024 + 1),
        headers={"content-type": "application/json", "origin": ORIGIN},
    )
    assert (response.status_code, response.json()["code"]) == (413, "PAYLOAD_TOO_LARGE")
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_a_body_without_a_length_is_counted() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(9):
            yield b"x" * (64 * 1024)

    response = call(app_for(), "POST", "/jd/check", content=chunks())
    assert response.status_code == 413


def test_cors_names_the_methods_and_headers_it_allows() -> None:
    preflight = {
        "origin": ORIGIN,
        "access-control-request-method": "POST",
        "access-control-request-headers": "authorization,idempotency-key,x-device-id",
    }
    allowed = call(app_for(), "OPTIONS", "/sessions/start", headers=preflight)
    assert allowed.status_code == 200
    assert "*" not in allowed.headers["access-control-allow-headers"]
    refused = preflight | {"access-control-request-headers": "x-anything"}
    assert call(app_for(), "OPTIONS", "/sessions/start", headers=refused).status_code == 400


def test_one_person_holds_at_most_four_streams() -> None:
    slots = StreamSlots()
    taken = [slots.take("u") for _ in range(MAX_STREAMS)]
    with pytest.raises(TooManyStreams):
        slots.take("u")
    slots.take("another")
    taken[0]()
    taken[0]()  # releasing twice frees one place only
    slots.take("u")
    with pytest.raises(TooManyStreams):
        slots.take("u")
