import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from app.adapters.db.admin_repo import MemoryAdminRepo
from app.config.settings import AppSettings
from app.container import Container
from app.main import create_app
from app.ports.auth import VerifiedUser
from tests.fakes.backend import FakeBackend, start_headers
from tests.fakes.fake_auth import USER_A

SID = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a02"
HELD = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a01"


class Role:
    def __init__(self, admin: bool) -> None:
        self.admin = admin

    def verify(self, token: str) -> VerifiedUser:
        return VerifiedUser(user_id=USER_A, is_admin=self.admin)


def world(admin: bool = True) -> tuple[Container, MemoryAdminRepo]:
    backend = FakeBackend()
    settings = AppSettings(_env_file=None, env="test")
    repos = backend.repos() | {"auth": Role(admin)}
    c = Container(settings, pipeline=backend.pipeline, llm=backend.llm, **repos)
    repo = MemoryAdminRepo()
    repo.calls = [
        {
            "at": datetime.now(UTC),
            "step": "tailor",
            "session_id": SID,
            "cost_usd": Decimal("0.10"),
            "fallback_used": False,
        },
        {
            "at": datetime.now(UTC),
            "step": "judge",
            "session_id": SID,
            "cost_usd": Decimal("0.05"),
            "fallback_used": True,
        },
    ]
    repo.held = [HELD]
    c._admin = repo
    return c, repo


def call(c: Container, method: str, path: str, body: Any = None) -> httpx.Response:
    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            return await http.request(method, path, json=body, headers=start_headers())

    return asyncio.run(main())


def test_everyone_else_sees_nothing_there() -> None:
    c, _ = world(admin=False)
    for method, path in [
        ("GET", "/admin/costs"),
        ("POST", "/admin/generation"),
        ("GET", "/admin/bonuses"),
        ("POST", "/admin/bonuses/approve"),
    ]:
        body = {"enabled": False, "user_ids": []} if method == "POST" else None
        assert call(c, method, path, body).status_code == 404, path


def test_costs_per_day_step_and_cv() -> None:
    c, _ = world()
    costs = call(c, "GET", "/admin/costs?days=30").json()
    assert costs["total_usd"] == "0.15"
    assert costs["per_cv_usd"] == "0.15"
    assert {s["step"]: s["calls"] for s in costs["steps"]} == {"tailor": 1, "judge": 1}
    assert costs["fallback_calls"] == 1
    assert costs["monthly_budget_usd"] == "30"
    one = call(c, "GET", f"/admin/sessions/{SID}/cost").json()
    assert [x["step"] for x in one["calls"]] == ["tailor", "judge"]


def test_pausing_stops_new_starts_and_is_recorded() -> None:
    c, _ = world()
    assert call(c, "POST", "/admin/generation", {"enabled": False}).status_code == 200
    assert c.start_guard.check().reason == "switched_off"
    call(c, "POST", "/admin/generation", {"enabled": True})
    assert c.start_guard.check().allowed
    actions = [e["action"] for e in c.audit.entries]  # type: ignore[attr-defined]
    assert actions == ["admin.generation", "admin.generation"]


def test_approving_a_held_bonus_grants_it_once() -> None:
    c, repo = world()
    assert call(c, "GET", "/admin/bonuses").json()["held"][0]["user_id"] == HELD
    assert call(c, "POST", "/admin/bonuses/approve", {"user_ids": [HELD]}).json() == {"approved": 1}
    assert call(c, "POST", "/admin/bonuses/approve", {"user_ids": [HELD]}).json() == {"approved": 0}
    assert repo.granted == [(HELD, 100)]
