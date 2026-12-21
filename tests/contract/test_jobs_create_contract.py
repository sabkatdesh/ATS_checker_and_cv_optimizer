"""JobsRepo.create_limited: memory fake offline, Postgres under M6_LIVE=1."""

from datetime import timedelta

import pytest

from app.domain.common import uuid7
from app.domain.jobs.errors import CreationRateLimited
from app.ports.jobs import JobRow
from tests.contract.test_jobs_repo_contract import OTHER, T0, USER, Harness, h  # noqa: F401


def test_create_limited_counts_every_kind_and_inserts(h: Harness) -> None:  # noqa: F811
    h.add(created_at=T0 - timedelta(minutes=50))
    h.add(created_at=T0 - timedelta(minutes=60))  # just left the window
    h.add(created_at=T0, user_id=OTHER)

    def new() -> JobRow:
        return JobRow(
            id=uuid7(),
            session_id=None,
            user_id=USER,
            kind="import_profile",
            status="queued",
            input={"cv_text": "x"},
            created_at=T0,
        )

    first, second = new(), new()
    h.jobs.create_limited(first, 2)
    stored = h.jobs.get(USER, first.id)
    assert stored is not None and stored.session_id is None and stored.input == {"cv_text": "x"}
    with pytest.raises(CreationRateLimited) as refused:
        h.jobs.create_limited(second, 2)
    assert (refused.value.limit, refused.value.retry_after_s) == (2, 600)
    assert h.jobs.get_any(second.id) is None
