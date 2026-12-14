"""Balance with held credits, the ledger cursor and the price quote."""

import base64
from datetime import UTC, datetime, timedelta

import pytest

from app.config.credit_settings import PaymentsSettings
from tests.fakes.backend import auth_header, fund
from tests.fakes.fake_auth import TOKEN_A, TOKEN_B, USER_A, USER_B

# Asia/Dhaka is UTC+6: this is noon on the 15th there; the day began at 18:00 UTC on the 14th.
NOON = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
DAY_START = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)


@pytest.fixture
def tiers(backend):
    backend.templates.rows += [
        {"id": "sleek", "tier": "designed", "is_active": True},
        {"id": "luxe", "tier": "premium", "is_active": True},
        {"id": "retired", "tier": "premium", "is_active": False},
    ]
    return backend


def _get(client, path, token=TOKEN_A):
    return client.get(path, headers=auth_header(token))


def _seed(backend, user_id, n):
    """n ledger rows; neighbours share a timestamp so the id has to break ties."""
    first = len(backend.credits.ledger_rows)
    for i in range(n):
        fund(backend, user_id, 1)
        backend.credits.ledger_rows[-1]["created_at"] = NOON + timedelta(seconds=i // 3)
    return [r["id"] for r in backend.credits.ledger_rows[first:]]


def _cursor(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def _walk(client, query="limit=20", token=TOKEN_A):
    pages, cursor = [], None
    while True:
        extra = f"&cursor={cursor}" if cursor else ""
        r = _get(client, f"/billing/ledger?{query}{extra}", token)
        assert r.status_code == 200
        pages.append([item["id"] for item in r.json()["items"]])
        cursor = r.json()["next_cursor"]
        if cursor is None:
            return pages


@pytest.mark.parametrize("path", ["/billing/ledger", "/billing/price-quote?template_id=classic"])
def test_new_reads_require_login(client, path):
    assert client.get(path).status_code == 401


def test_balance_shows_held_while_a_reservation_is_open(client, backend):
    fund(backend, USER_A, 20)
    reservation = backend.credit_ops.reserve(USER_A, "s1", 8, "reserve:s1")
    r = _get(client, "/billing/balance")
    assert r.json() == {
        "balance": 12,
        "held": 8,
        "total": 20,
        "cost_per_cv": 8,
        "buy_credits_live": False,
    }
    backend.credit_ops.settle(reservation, 8, f"settle:{reservation}")
    after = _get(client, "/billing/balance").json()
    assert (after["balance"], after["held"], after["total"]) == (12, 0, 12)


def test_balance_reports_the_buy_credits_flag(client):
    client.app.state.container.settings.payments = PaymentsSettings(buy_credits_live=True)
    assert _get(client, "/billing/balance").json()["buy_credits_live"] is True


def test_ledger_item_shape(client, backend):
    fund(backend, USER_A, 20)
    backend.credit_ops.reserve(USER_A, "s1", 8, "reserve:s1")
    row = backend.credits.ledger_rows[-1]
    row["created_at"] = datetime(2027, 1, 1, tzinfo=UTC)
    body = _get(client, "/billing/ledger").json()
    assert body["items"][0] == {
        "id": row["id"],
        "amount": 0,
        "held_change": 8,
        "type": "reserve",
        "description": "Credits reserved",
        "session_id": "s1",
        "created_at": "2027-01-01T00:00:00+00:00",
    }
    assert body["next_cursor"] is None


def test_ledger_of_a_new_user_is_empty(client):
    assert _get(client, "/billing/ledger").json() == {"items": [], "next_cursor": None}


def test_paging_45_rows_at_20(client, backend):
    mine = _seed(backend, USER_A, 45)
    _seed(backend, USER_B, 3)
    pages = _walk(client)
    assert [len(p) for p in pages] == [20, 20, 5]
    assert [i for p in pages for i in p] == mine[::-1]  # newest first, no duplicates


def test_a_full_last_page_has_no_next_cursor(client, backend):
    _seed(backend, USER_A, 40)
    assert [len(p) for p in _walk(client)] == [20, 20]


@pytest.mark.parametrize(
    ("query", "size"), [("", 20), ("?limit=0", 1), ("?limit=-5", 1), ("?limit=1000", 100)]
)
def test_limit_defaults_to_20_and_is_clamped(client, backend, query, size):
    _seed(backend, USER_A, 101)
    assert len(_get(client, f"/billing/ledger{query}").json()["items"]) == size


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "garbage",
        "!!!!",
        "%C3%A9",
        _cursor("no separator"),
        _cursor("yesterday|1"),
        _cursor("2026-12-15T06:00:00|1"),  # no time zone
        _cursor("2026-12-15T06:00:00+00:00|x"),
        _cursor("2026-12-15T06:00:00+00:00|0"),
        _cursor("2026-12-15T06:00:00+00:00|-1"),
        _cursor("2026-12-15T06:00:00+00:00| 1"),
        _cursor("2026-12-15T06:00:00+00:00|9223372036854775808"),
        _cursor("2026-12-15T06:00:00+00:00|1|2"),
        _cursor("2026-12-15T06:00:00+00:00|1") + "A",
        _cursor("2026-12-15T06:00:00+00:00|1")[:-3],
        base64.urlsafe_b64encode(b"\xff\xfe|1").decode(),
    ],
)
def test_bad_cursor_is_422(client, backend, cursor):
    _seed(backend, USER_A, 2)
    r = _get(client, f"/billing/ledger?cursor={cursor}")
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "INVALID_CURSOR"


def test_another_users_cursor_returns_only_the_callers_rows(client, backend):
    mine_b = _seed(backend, USER_B, 3)
    _seed(backend, USER_A, 3)
    cursor = _get(client, "/billing/ledger?limit=1").json()["next_cursor"]
    r = _get(client, f"/billing/ledger?cursor={cursor}", TOKEN_B)
    assert r.status_code == 200
    assert [i["id"] for i in r.json()["items"]] == mine_b[::-1]


@pytest.mark.parametrize(
    ("template", "options", "tier", "parts", "price"),
    [
        ("classic", "", "standard", (8, 0, 0), 8),
        ("sleek", "", "designed", (10, 0, 0), 10),
        ("luxe", "", "premium", (12, 0, 0), 12),
        ("classic", "&cover_letter=true", "standard", (8, 5, 0), 13),
        ("classic", "&deep_tailoring=true", "standard", (8, 0, 3), 11),
        ("luxe", "&cover_letter=true&deep_tailoring=true", "premium", (12, 5, 3), 20),
    ],
)
def test_quote_values(client, tiers, template, options, tier, parts, price):
    fund(tiers, USER_A, 100)
    r = _get(client, f"/billing/price-quote?template_id={template}{options}")
    assert r.status_code == 200
    assert r.json() == {
        "price": price,
        "breakdown": dict(zip(("tier", "cover_letter", "deep_tailoring"), parts, strict=True)),
        "tier": tier,
        "available": 100,
        "sufficient": True,
        "daily_remaining": 5,
    }


@pytest.mark.parametrize(("funded", "sufficient"), [(10, False), (15, False), (16, True)])
def test_quote_sufficient_counts_held_credits(client, backend, funded, sufficient):
    fund(backend, USER_A, funded)
    backend.credit_ops.reserve(USER_A, "s1", 8, "reserve:s1")
    body = _get(client, "/billing/price-quote?template_id=classic").json()
    assert (body["available"], body["sufficient"]) == (funded - 8, sufficient)


def test_quote_without_a_template_prices_the_preferred_one(client, tiers):
    assert _get(client, "/billing/price-quote").json()["price"] == 8
    tiers.master_profiles.upsert_default(USER_A, {"preferred_template": "luxe"})
    assert _get(client, "/billing/price-quote").json()["price"] == 12


@pytest.mark.parametrize("template", ["nope", "retired", ""])
def test_quote_for_an_unknown_template_is_422(client, tiers, template):
    r = _get(client, f"/billing/price-quote?template_id={template}")
    assert (r.status_code, r.json()["code"]) == (422, "TEMPLATE_UNKNOWN")


def _sessions(client, backend, *rows):
    client.app.state.container.clock = lambda: NOON
    for status, created_at in rows:
        backend.sessions.seed(USER_A, status=status, created_at=created_at)


def _remaining(client):
    return _get(client, "/billing/price-quote?template_id=classic").json()["daily_remaining"]


def test_daily_remaining_skips_failed_and_earlier_days(client, backend):
    _sessions(
        client,
        backend,
        ("succeeded", DAY_START),
        ("running", NOON),
        ("failed", NOON),
        ("succeeded", DAY_START - timedelta(seconds=1)),
    )
    assert _remaining(client) == 3


def test_daily_remaining_is_never_negative(client, backend):
    _sessions(client, backend, *[("succeeded", NOON)] * 7)
    assert _remaining(client) == 0


def test_daily_remaining_is_null_for_a_paid_user(client, backend):
    backend.profiles.paid.add(USER_A)
    _sessions(client, backend, ("succeeded", NOON))
    assert _remaining(client) is None
