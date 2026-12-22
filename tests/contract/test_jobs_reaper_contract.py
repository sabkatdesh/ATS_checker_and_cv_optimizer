"""The reaper's guarded updates and queries: memory fake offline, Postgres under M6_LIVE=1."""

from datetime import timedelta

import pytest

from tests.contract.test_jobs_repo_contract import T0, Harness, h  # noqa: F401 - the fixture

OLD = T0 - timedelta(seconds=400)


def test_requeue_needs_the_seq_that_was_read(h: Harness) -> None:  # noqa: F811
    job = h.add(status="running", enqueue_seq=2, heartbeat_at=OLD)
    assert h.jobs.transition(job.id, "requeue", T0, if_seq=1) is None
    row = h.jobs.transition(job.id, "requeue", T0, if_seq=2, heartbeat_at=T0)
    assert row is not None and (row.status, row.heartbeat_at) == ("queued", T0)
    assert row.enqueue_seq == 3  # moved in the same update
    assert h.jobs.transition(job.id, "requeue", T0, if_seq=2) is None


def test_a_requeued_job_is_out_of_reach_of_the_run_it_was_taken_from(h: Harness) -> None:  # noqa: F811
    """`fail` and `cancel` are legal from `queued`: the seq is what stops the old run."""
    job = h.add(status="running", enqueue_seq=1, heartbeat_at=OLD)
    queued = h.jobs.transition(job.id, "requeue", T0, if_seq=1)
    for event in ("fail", "cancel", "abandon", "succeed", "pause"):
        assert h.jobs.transition(job.id, event, T0, if_seq=1) is None  # type: ignore[arg-type]
    assert h.jobs.get_any(job.id) == queued
    assert h.jobs.claim(job.id, 1, T0) is None  # nor by a late delivery of the old seq
    assert h.jobs.claim(job.id, 2, T0) is not None


@pytest.mark.parametrize(
    ("event", "status"),
    [("succeed", "running"), ("fail", "running"), ("pause", "running"), ("cancel", "running"),
     ("confirm_cancel", "cancelling")],
)  # fmt: skip
def test_a_replaced_run_moves_nothing(h: Harness, event, status) -> None:  # noqa: F811
    job = h.add(status=status, enqueue_seq=2)
    assert h.jobs.transition(job.id, event, T0, if_seq=1) is None
    row = h.jobs.get_any(job.id)
    assert row is not None and (row.status, row.finished_at) == (status, None)
    assert h.jobs.transition(job.id, event, T0, if_seq=2) is not None


def test_reenqueue_wins_once(h: Harness) -> None:  # noqa: F811
    job = h.add(status="queued", enqueue_seq=1)
    assert h.jobs.reenqueue(job.id, 1, T0) == 2
    assert h.jobs.reenqueue(job.id, 1, T0) is None
    row = h.jobs.get_any(job.id)
    assert row is not None and (row.enqueue_seq, row.enqueued_at) == (2, T0)
    assert h.jobs.reenqueue(h.add(status="running", enqueue_seq=1).id, 1, T0) is None


def test_session_mismatches(h: Harness) -> None:  # noqa: F811
    """Every session here is a draft: neither ended nor awaiting input."""
    ended = h.add(status="failed", finished_at=OLD)
    just_ended = h.add(status="failed", finished_at=T0)
    paused = h.add(status="awaiting_input", heartbeat_at=OLD)
    just_paused = h.add(status="awaiting_input", heartbeat_at=T0)
    running = h.add(status="running", heartbeat_at=OLD)
    long_ago = h.add(status="failed", finished_at=T0 - timedelta(days=8))
    paused_long = h.add(status="awaiting_input", heartbeat_at=T0 - timedelta(days=8))
    cutoff = T0 - timedelta(seconds=300)
    found = {r.id for r in h.jobs.session_mismatches(cutoff, cutoff)}
    assert {ended.id, paused.id, paused_long.id} <= found
    assert not found & {just_ended.id, just_paused.id, running.id, long_ago.id}


def test_for_holds(h: Harness) -> None:  # noqa: F811
    job, other = h.add(), h.add()
    assert job.session_id is not None
    assert [r.id for r in h.jobs.for_holds([other.id], [job.session_id])] == [job.id]
    assert h.jobs.for_holds([], []) == []


def test_ended_jobs_without_checkpoints_or_holds_are_not_listed(h: Harness) -> None:  # noqa: F811
    job = h.add(status="failed", finished_at=OLD)
    left = h.jobs.with_leftover_checkpoints(T0 - timedelta(days=7), T0)
    held = h.jobs.terminal_with_held_reservation(T0)
    assert job.id not in {r.id for r in [*left, *held]}
