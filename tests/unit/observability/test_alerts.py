"""Each money alert is exactly one Sentry event, named by its tag and fingerprint."""

import pytest
import sentry_sdk
import structlog

from app.adapters.db.errors import DbUnavailable
from app.api.credit_problems import credit_problems
from app.api.errors import AppError
from app.config.settings import AppSettings
from app.container import Container
from app.domain.credits.errors import CreditsRejected, UnknownTier
from app.observability.alerts import alert_warning
from app.observability.logging import configure_logging
from app.observability.sentry import init_sentry
from app.services.settlement import settle_session
from tests.fakes.backend import FakeBackend, fund
from tests.fakes.fake_auth import USER_A
from tests.fakes.sentry_capture import PII_DEPRECATION, captured_sentry

pytestmark = pytest.mark.filterwarnings(PII_DEPRECATION)
TID = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a05"


@pytest.fixture
def events(monkeypatch):
    """The app's own logging and Sentry setup, so an error log would be an event too."""
    with captured_sentry(monkeypatch) as (settings, sent):
        configure_logging(settings.obs)
        init_sentry(settings)
        yield sent


def _assert_one(events: list, name: str) -> None:
    sentry_sdk.flush()
    [event] = events
    assert event["tags"] == {"alert": name}
    assert event["fingerprint"] == [name]


def test_a_failed_settlement(events):
    backend = FakeBackend()
    fund(backend, USER_A, 100)
    backend.credit_ops.reserve(USER_A, TID, 13, f"reserve:{TID}")

    def boom(*args):
        raise DbUnavailable

    backend.credit_ops.settle = boom
    c = Container(AppSettings(_env_file=None, env="test"), **backend.repos())
    assert settle_session(c, USER_A, TID, "failed", "not_analysed") is None
    _assert_one(events, "credits.settle_failed")


@pytest.mark.parametrize(
    ("error", "name"),
    [
        (CreditsRejected("IDEMPOTENCY_MISMATCH"), "credits.idempotency_mismatch"),
        (CreditsRejected("INVALID_AMOUNT"), "credits.rejected"),
        (UnknownTier("gold"), "credits.unknown_tier"),
    ],
)
def test_a_ledger_rejection(events, error, name):
    with pytest.raises(AppError), credit_problems(lambda: 0):
        raise error
    _assert_one(events, name)


def test_other_error_logs_still_reach_sentry(events):
    structlog.get_logger("pipeline").error("pipeline.broken")
    sentry_sdk.flush()
    assert len(events) == 1


def test_a_warning_alert_is_one_warning_event(events):
    alert_warning("job.reenqueued_again", job_id="j1")
    _assert_one(events, "job.reenqueued_again")
    assert events[0]["level"] == "warning"
