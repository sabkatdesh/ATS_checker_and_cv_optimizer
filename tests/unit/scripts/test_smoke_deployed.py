import json

import httpx

from scripts.smoke_deployed import Target, check_generation, check_public

SHA = "a" * 40
TARGET = Target("https://api.example.test", "https://example.test", SHA)


class Api:
    """A healthy deployment; a test changes one thing."""

    def __init__(self) -> None:
        self.release = SHA
        self.docs = 404
        self.cors_open = False
        self.status = ["awaiting_hitl", "running", "succeeded"]
        self.balances = [100, 90]
        self.pdf = b"%PDF-1.7 x"
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path == "/health/deep":
            return httpx.Response(200, json={"db": "ok", "release": self.release})
        if path in ("/docs", "/openapi.json"):
            return httpx.Response(self.docs)
        if request.method == "OPTIONS":
            origin = request.headers["origin"]
            allowed = self.cors_open or origin == TARGET.origin
            headers = {"access-control-allow-origin": origin} if allowed else {}
            return httpx.Response(200 if allowed else 400, headers=headers)
        if path == "/auth/v1/token":
            return httpx.Response(200, json={"access_token": "t"})
        if path == "/billing/balance":
            return httpx.Response(200, json={"balance": self.balances.pop(0)})
        if path == "/sessions/start":
            assert request.headers["idempotency-key"]
            return httpx.Response(202, json={"thread_id": "s", "price": 10})
        if path == "/sessions/s/status":
            return httpx.Response(200, json={"status": self.status.pop(0)})
        if path == "/sessions/s/reply":
            assert json.loads(request.content) == {"skipped": True}
            return httpx.Response(200, json={})
        if path == "/sessions/s/download":
            return httpx.Response(200, json={"url": "https://files.example.test/cv.pdf"})
        return httpx.Response(200, content=self.pdf)


def client(api: Api) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(api))


def test_a_healthy_deployment_passes() -> None:
    assert check_public(client(Api()), TARGET) == []


def test_the_wrong_release_open_docs_and_open_cors_are_each_reported() -> None:
    api = Api()
    api.release, api.docs, api.cors_open = "b" * 40, 200, True
    assert check_public(client(api), TARGET) == [
        "release is not the expected commit",
        "/docs is served",
        "/openapi.json is served",
        "CORS allows a foreign origin",
    ]


def generate(api: Api) -> list[str]:
    return check_generation(
        client(api), TARGET, "https://abc.supabase.test", "key", "a@b.test", "pw", pause=0
    )


def test_a_generation_answers_downloads_and_is_charged_once() -> None:
    api = Api()
    assert generate(api) == []
    assert "POST /sessions/s/reply" in api.calls


def test_a_wrong_charge_and_a_broken_file_are_reported() -> None:
    api = Api()
    api.balances, api.pdf = [100, 80], b"<html>"
    assert generate(api) == ["the download is not a PDF", "charged 20, quoted 10"]


def test_a_failed_job_is_reported_without_its_content() -> None:
    api = Api()
    api.status = ["failed"]
    assert generate(api) == ["the generation ended as failed"]
