from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.db.account_repo import MemoryAccountRepo
from app.domain.terms import TERMS_VERSION
from app.services.account import (
    JobRunning,
    ReauthRequired,
    accept_terms,
    cancel_deletion,
    purge_due,
    request_deletion,
)

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
FRESH = int(NOW.timestamp()) - 60


def test_deletion_waits_seven_days_and_can_be_cancelled() -> None:
    repo = MemoryAccountRepo()
    assert request_deletion(repo, "u", FRESH, NOW, grace_days=7) == NOW + timedelta(days=7)
    cancel_deletion(repo, "u")
    assert repo.get("u").delete_after is None


@pytest.mark.parametrize("signed_in", [None, FRESH - 300])
def test_deletion_needs_a_recent_sign_in(signed_in: int | None) -> None:
    with pytest.raises(ReauthRequired):
        request_deletion(MemoryAccountRepo(), "u", signed_in, NOW, grace_days=7)


def test_deletion_waits_for_a_running_job() -> None:
    repo = MemoryAccountRepo()
    repo.active.add("u")
    with pytest.raises(JobRunning):
        request_deletion(repo, "u", FRESH, NOW, grace_days=7)


def test_accepting_stores_the_current_version() -> None:
    repo = MemoryAccountRepo()
    accept_terms(repo, "u", NOW)
    assert repo.get("u").terms_version == TERMS_VERSION


def test_only_accounts_past_their_date_are_purged_and_a_failure_is_retried() -> None:
    repo, purged = MemoryAccountRepo(), []
    request_deletion(repo, "due", FRESH, NOW, grace_days=7)
    request_deletion(repo, "broken", FRESH, NOW, grace_days=7)
    request_deletion(repo, "later", FRESH, NOW, grace_days=9)

    def purge(user_id: str) -> None:
        if user_id == "broken":
            raise RuntimeError("storage down")
        purged.append(user_id)

    assert purge_due(repo, purge, NOW + timedelta(days=6)) == (0, 0)
    assert purge_due(repo, purge, NOW + timedelta(days=8)) == (1, 1)
    assert purged == ["due"]
