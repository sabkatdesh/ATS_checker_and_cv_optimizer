from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest

from app.adapters.clock import SystemClock
from app.domain.jobs.status import CAP_COUNTED, TERMINAL, JobStatus
from app.domain.jobs.transitions import (
    IllegalTransition,
    JobEvent,
    next_status,
    sources,
)
from app.ports.clock import Clock
from tests.fakes.frozen_clock import FrozenClock

STATUSES: tuple[JobStatus, ...] = get_args(JobStatus)
EVENTS: tuple[JobEvent, ...] = get_args(JobEvent)

# (from, event) -> to. Everything not listed is illegal.
TABLE: dict[tuple[str, str], str] = {
    ("queued", "claim"): "running",
    ("queued", "cancel"): "cancelled",
    ("queued", "fail"): "failed",
    ("running", "pause"): "awaiting_input",
    ("running", "cancel"): "cancelling",
    ("running", "succeed"): "succeeded",
    ("cancelling", "succeed"): "succeeded",
    ("running", "fail"): "failed",
    ("cancelling", "fail"): "failed",
    ("running", "requeue"): "queued",
    ("cancelling", "requeue"): "queued",
    ("cancelling", "confirm_cancel"): "cancelled",
    ("awaiting_input", "resume"): "queued",
    ("awaiting_input", "cancel"): "cancelled",
    ("awaiting_input", "expire"): "expired",
    ("cancelling", "cancel"): "cancelling",
    ("queued", "abandon"): "failed",
    ("queued", "unresume"): "awaiting_input",
}


def test_universe_is_8_by_11() -> None:
    assert len(STATUSES) == 8
    assert len(EVENTS) == 11


@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("status", STATUSES)
def test_every_pair_is_legal_or_raises(status: JobStatus, event: JobEvent) -> None:
    expected = TABLE.get((status, event))
    if expected is None:
        with pytest.raises(IllegalTransition) as exc:
            next_status(status, event)
        assert exc.value.current == status
        assert exc.value.event == event
    else:
        assert next_status(status, event) == expected


def test_terminal_set() -> None:
    assert TERMINAL == {"succeeded", "failed", "cancelled", "expired"}
    assert CAP_COUNTED == {"queued", "running", "cancelling"}


@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("status", sorted(TERMINAL))
def test_terminal_states_accept_nothing(status: JobStatus, event: JobEvent) -> None:
    with pytest.raises(IllegalTransition):
        next_status(status, event)


@pytest.mark.parametrize("event", EVENTS)
def test_sources_matches_table(event: JobEvent) -> None:
    expected = {frm for (frm, ev) in TABLE if ev == event}
    assert sources(event) == frozenset(expected)


def test_frozen_clock_advances() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    clock = FrozenClock(start)
    assert clock.now() == start
    clock.advance(90)
    assert clock.now() == start + timedelta(seconds=90)


def test_system_clock_is_utc_aware() -> None:
    clock: Clock = SystemClock()
    now = clock.now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)
