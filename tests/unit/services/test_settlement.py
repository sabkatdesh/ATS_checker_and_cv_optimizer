"""settle_session: one capture/release pair per reservation, and it never raises."""

import pytest
import structlog
from structlog.testing import capture_logs

from app.adapters.db.errors import DbUnavailable
from app.config.settings import AppSettings
from app.container import Container
from app.domain.credits.errors import AlreadySettled, CreditsRejected
from app.services.settlement import settle_session
from tests.fakes.backend import FakeBackend, fund
from tests.fakes.fake_auth import USER_A, USER_B

TID = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a05"


@pytest.fixture(autouse=True)
def _fresh_structlog():
    structlog.reset_defaults()


@pytest.fixture
def sentry(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr("sentry_sdk.capture_message", lambda message, **k: sent.append(message))
    return sent


def _setup(amount: int = 13) -> tuple[Container, FakeBackend, str]:
    backend = FakeBackend()
    fund(backend, USER_A, 100)
    reservation_id = backend.credit_ops.reserve(USER_A, TID, amount, f"reserve:{TID}")
    c = Container(AppSettings(_env_file=None, env="test"), **backend.repos())
    return c, backend, reservation_id


def _pair(backend: FakeBackend) -> list[tuple[str, str]]:
    return [
        (r["kind"], r["idempotency_key"])
        for r in backend.credits.ledger_rows
        if r["kind"] in ("capture", "release")
    ]


def test_settles_under_the_reservation_key():
    c, backend, rid = _setup()
    assert settle_session(c, USER_A, TID, "cancelled", "rewrite_started") == 6
    assert _pair(backend) == [
        ("capture", f"settle:{rid}:capture"),
        ("release", f"settle:{rid}:release"),
    ]
    assert backend.credits.balance(USER_A) == (94, 0)


@pytest.mark.parametrize("second", ["cancelled", "succeeded", "failed"])
def test_a_second_settle_changes_nothing(second, sentry):
    c, backend, _ = _setup()
    assert settle_session(c, USER_A, TID, "cancelled", "rewrite_started") == 6
    with capture_logs() as logs:
        assert settle_session(c, USER_A, TID, second, "rewrite_started") is None
    assert [(e["event"], e["log_level"]) for e in logs] == [("credits.already_settled", "info")]
    assert len(_pair(backend)) == 2
    assert backend.credits.balance(USER_A) == (94, 0)
    assert sentry == []


@pytest.mark.parametrize("user_id", [USER_A, USER_B])
def test_no_reservation_is_none(user_id, sentry):
    c, backend, _ = _setup()
    other = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a06" if user_id == USER_A else TID
    assert settle_session(c, user_id, other, "succeeded", "rewrite_started") is None
    assert _pair(backend) == []
    assert sentry == []


def test_losing_the_race_inside_the_database_is_info_only(sentry):
    c, backend, _ = _setup()

    def lost(*args):
        raise AlreadySettled

    backend.credit_ops.settle = lost
    with capture_logs() as logs:
        assert settle_session(c, USER_A, TID, "succeeded", "rewrite_started") is None
    assert [(e["event"], e["log_level"]) for e in logs] == [("credits.already_settled", "info")]
    assert sentry == []


@pytest.mark.parametrize("broken", ["open_reservation", "settle"])
@pytest.mark.parametrize("error", [DbUnavailable(), CreditsRejected("RESERVATION_NOT_FOUND")])
def test_other_errors_are_reported_not_raised(broken, error, sentry):
    c, backend, _ = _setup()

    def boom(*args):
        raise error

    setattr(backend.credit_ops, broken, boom)
    with capture_logs() as logs:
        assert settle_session(c, USER_A, TID, "failed", "not_analysed") is None
    assert [(e["event"], e["log_level"]) for e in logs] == [("credits.settle_failed", "error")]
    assert sentry == ["credits.settle_failed"]
    assert backend.credits.balance(USER_A) == (100, 13)


@pytest.mark.parametrize(("amount", "captured"), [(13, 8), (3, 0)])
def test_an_undelivered_cover_letter_fee_is_returned(amount, captured):
    c, backend, _ = _setup(amount)
    got = settle_session(
        c, USER_A, TID, "succeeded", "rewrite_started", cover_letter_undelivered=True
    )
    assert got == captured
    assert backend.credits.balance(USER_A) == (100 - captured, 0)
