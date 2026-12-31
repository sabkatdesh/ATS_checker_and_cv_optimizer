import asyncio
from typing import Any

import httpx

from app.config.settings import AppSettings
from app.container import Container
from app.main import create_app
from tests.fakes.backend import FakeBackend, start_headers
from tests.fakes.fake_auth import USER_A

PROFILE = {"full_name": "Synthetic Person", "work_experience": []}


def world(text: str) -> tuple[Container, str]:
    backend = FakeBackend()
    sid = backend.sessions.seed(
        USER_A, status="succeeded", source_cv=PROFILE, cover_letter_text=text, tailored_cv={"a": 1}
    )
    path = f"{USER_A}/{sid}/cover_letter.pdf"
    backend.renders.add(USER_A, sid, pdf_path=path, content_hash="h", template_id="cover_letter")
    settings = AppSettings(_env_file=None, env="test")
    c = Container(settings, pipeline=backend.pipeline, llm=backend.llm, **backend.repos())
    return c, sid


def call(c: Container, method: str, path: str, body: Any = None) -> httpx.Response:
    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            return await http.request(method, path, json=body, headers=start_headers())

    return asyncio.run(main())


def test_no_route_hands_out_an_unchecked_letter() -> None:
    c, sid = world("I saved 40% of costs.")
    download = call(c, "GET", f"/sessions/{sid}/download?kind=cover_letter")
    assert (download.status_code, download.json()["code"]) == (409, "LETTER_UNCHECKED")
    redirect = call(c, "GET", f"/sessions/{sid}/cover-letter.pdf")
    assert redirect.status_code == 409
    assert call(c, "GET", f"/sessions/{sid}/status").json()["cover_letter_pdf_url"] is None


def test_the_session_list_hands_out_no_letter_link() -> None:
    """The list lacks the CV and answers a letter is checked against."""
    c, _ = world("I led the team.")
    rows = call(c, "GET", "/sessions").json()["sessions"]
    assert [row["cover_letter_pdf_url"] for row in rows] == [None]


def test_saying_it_is_true_opens_the_download() -> None:
    c, sid = world("I saved 40% of costs.")
    claims = call(c, "GET", f"/sessions/{sid}/cover-letter/check").json()["claims"]
    assert [(x["kind"], x["value"]) for x in claims] == [("number", "40")]
    ids = {"ids": [claims[0]["id"]]}
    assert call(c, "POST", f"/sessions/{sid}/cover-letter/confirm", ids).json()["claims"] == []
    assert call(c, "GET", f"/sessions/{sid}/download?kind=cover_letter").status_code == 200


def test_another_persons_letter_is_not_found() -> None:
    c, sid = world("I saved 40%.")
    other = c.sessions.rows[sid]  # type: ignore[attr-defined]
    other["user_id"] = "someone-else"
    assert call(c, "GET", f"/sessions/{sid}/cover-letter/check").status_code == 404
