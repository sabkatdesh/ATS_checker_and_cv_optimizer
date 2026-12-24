"""GET /sessions page by page."""

from datetime import UTC, datetime

from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A, USER_B


def _seed(backend, n, user=USER_A):
    at = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        backend.sessions.seed(
            user, status="succeeded", created_at=at, jd_title=f"Job {i}", open_claims=i % 2
        )
        for i in range(n)
    ]


def _page(client, query="", headers=None):
    reply = client.get(f"/sessions{query}", headers=headers or auth_header())
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_pages_have_no_gaps_or_repeats_with_equal_times(client, backend):
    ids = _seed(backend, 7)
    seen, query = [], "?limit=3"
    while True:
        body = _page(client, query)
        seen += [s["thread_id"] for s in body["sessions"]]
        if body["next_cursor"] is None:
            break
        query = f"?limit=3&cursor={body['next_cursor']}"
    assert sorted(seen) == sorted(ids) and len(seen) == 7


def test_items_carry_title_and_open_claims(client, backend):
    _seed(backend, 2)
    items = _page(client)["sessions"]
    assert {i["title"] for i in items} == {"Job 0", "Job 1"}
    assert sorted(i["open_claims"] for i in items) == [0, 1]
    assert {i["company"] for i in items} == {None} and {i["thumbnail_url"] for i in items} == {None}


def test_without_parameters_the_newest_fifty(client, backend):
    _seed(backend, 51)
    body = _page(client)
    assert len(body["sessions"]) == 50 and body["next_cursor"]


def test_another_users_cursor_shows_only_your_own(client, backend):
    _seed(backend, 3)
    [mine] = _seed(backend, 1, USER_B)
    cursor = _page(client, "?limit=1")["next_cursor"]
    theirs = _page(client, f"?cursor={cursor}", auth_header(TOKEN_B))["sessions"]
    assert {s["thread_id"] for s in theirs} <= {mine}


def test_bad_limit_and_cursor_are_refused(client, backend):
    assert client.get("/sessions?limit=51", headers=auth_header()).status_code == 422
    reply = client.get("/sessions?cursor=nonsense", headers=auth_header())
    assert (reply.status_code, reply.json()["code"]) == (400, "INVALID_CURSOR")
