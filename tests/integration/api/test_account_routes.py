import asyncio
import time
from typing import Any

import httpx

from app.config.settings import AppSettings
from app.container import Container
from app.domain.terms import TERMS_VERSION
from app.main import create_app
from app.ports.account import AccountRow
from app.ports.auth import VerifiedUser
from tests.fakes.backend import FakeBackend, start_headers
from tests.fakes.fake_auth import TOKEN_A, USER_A


class Signed:
    """Every token is USER_A, who signed in `age_s` seconds ago."""

    def __init__(self, age_s: int = 30, user_id: str = USER_A) -> None:
        self.age_s, self.user_id = age_s, user_id

    def verify(self, token: str) -> VerifiedUser:
        at = int(time.time()) - self.age_s
        return VerifiedUser(user_id=self.user_id, email="a@example.com", auth_time=at)


def world(**overrides: Any) -> tuple[FakeBackend, Container]:
    backend = FakeBackend()
    repos = backend.repos() | {"auth": Signed()} | overrides
    settings = AppSettings(_env_file=None, env="test")
    return backend, Container(settings, pipeline=backend.pipeline, llm=backend.llm, **repos)


def call(c: Container, method: str, path: str, body: Any = None) -> httpx.Response:
    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            headers = start_headers(TOKEN_A)
            return await http.request(method, path, json=body, headers=headers)

    return asyncio.run(main())


def test_terms_are_shown_and_accepted() -> None:
    backend, c = world()
    backend.accounts.rows[USER_A] = AccountRow()
    assert call(c, "GET", "/account").json()["terms_accepted"] is False
    body = {"version": TERMS_VERSION, "over_18": True}
    assert call(c, "POST", "/account/accept-terms", body).status_code == 200
    assert call(c, "GET", "/account").json()["terms_accepted"] is True


def test_an_old_version_or_a_minor_is_not_accepted() -> None:
    _, c = world()
    old = call(c, "POST", "/account/accept-terms", {"version": "2000-01-01", "over_18": True})
    young = call(c, "POST", "/account/accept-terms", {"version": TERMS_VERSION, "over_18": False})
    assert (old.json()["code"], young.json()["code"]) == ("TERMS_OUTDATED", "AGE_REQUIRED")


def test_delete_then_keep() -> None:
    backend, c = world()
    assert call(c, "POST", "/account/delete").status_code == 200
    assert backend.accounts.rows[USER_A].delete_after is not None
    call(c, "POST", "/account/delete/cancel")
    assert backend.accounts.rows[USER_A].delete_after is None


def test_delete_with_an_old_sign_in_is_refused() -> None:
    _, c = world(auth=Signed(age_s=3600))
    response = call(c, "POST", "/account/delete")
    assert (response.status_code, response.json()["code"]) == (401, "REAUTH_REQUIRED")


def test_no_new_work_without_terms_or_while_closing() -> None:
    backend, c = world()
    body = {"cv_text": "Synthetic person. " * 20}
    backend.accounts.rows[USER_A] = AccountRow()
    assert call(c, "POST", "/profile/import-cv", body).json()["code"] == "TERMS_REQUIRED"
    backend.accounts.rows[USER_A] = AccountRow(TERMS_VERSION, delete_after=c.job_clock.now())
    assert call(c, "POST", "/profile/import-cv", body).json()["code"] == "ACCOUNT_CLOSING"


def test_the_export_link_is_for_the_callers_own_zip() -> None:
    owner = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a01"
    backend, c = world(auth=Signed(user_id=owner))
    response = call(c, "POST", "/account/export")
    assert response.status_code == 200, response.text
    assert f"exports/{owner}/" in response.json()["url"]
