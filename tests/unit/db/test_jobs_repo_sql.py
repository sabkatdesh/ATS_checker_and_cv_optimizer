"""SQL text of the jobs repositories: user scoping, conditional transitions, bound values."""

import re

import pytest

from app.adapters.db import job_events_repo, jobs_sql
from app.domain.jobs.transitions import sources

_USER_PATH = [
    jobs_sql.GET,
    jobs_sql.FOR_SESSION,
    jobs_sql.COUNT_CAP,
    jobs_sql.CREATED_SINCE,
    jobs_sql.TAKE_RESULT,
]


@pytest.mark.parametrize("sql", _USER_PATH)
def test_user_queries_scope_user_id(sql: str) -> None:
    assert "user_id = %s" in sql


def test_request_cancel_sql_scopes_user_id() -> None:
    sql = jobs_sql.transition_sql("cancel", {"cancel_requested_at": 1}, user_scoped=True)
    assert "user_id = %(user_id)s" in sql
    system = jobs_sql.transition_sql("cancel", {}, user_scoped=False)
    assert "user_id" not in system.split(" where ")[1].split(" returning ")[0]


def test_transition_sql_is_conditional() -> None:
    sql = jobs_sql.transition_sql("succeed", {"error_code": None}, user_scoped=False)
    assert "status = ANY(%(sources)s)" in sql
    assert "updated_at = %(now)s" in sql
    assert "finished_at = case when status in ('cancelling', 'running')" in sql
    assert re.search(r"status = case status when 'cancelling' then 'succeeded'", sql)
    assert sources("succeed") == {"running", "cancelling"}
    pause = jobs_sql.transition_sql("pause", {}, user_scoped=False).split(" returning ")[0]
    assert "finished_at" not in pause


def test_transition_rejects_unlisted_columns() -> None:
    with pytest.raises(ValueError):
        jobs_sql.transition_sql("fail", {"status; drop table jobs": 1}, user_scoped=False)


def test_runtime_updates_stamp_updated_at() -> None:
    for sql in (
        jobs_sql.CLAIM,
        jobs_sql.MARK_ENQUEUED,
        jobs_sql.HEARTBEAT,
        jobs_sql.SET_PROGRESS,
        jobs_sql.TAKE_RESULT,
        jobs_sql.CLEAR_RESULTS,
    ):
        assert "updated_at = %s" in sql


def test_claim_is_conditional_on_status_and_seq() -> None:
    assert "status = ANY(%s)" in jobs_sql.CLAIM and "enqueue_seq = %s" in jobs_sql.CLAIM
    assert "attempt = attempt + 1" in jobs_sql.CLAIM


def test_append_is_single_statement() -> None:
    sql = job_events_repo.APPEND
    assert sql.count(";") == 0 and "event_seq = event_seq + 1" in sql and "insert into" in sql


def test_insert_honours_created_at() -> None:
    assert "coalesce(%s, now())" in jobs_sql.INSERT
    assert jobs_sql.INSERT.count("%s") == 22


def test_abandon_matches_only_queued_and_clears_the_key():
    sql = jobs_sql.transition_sql(
        "abandon", {"error_code": "X", "idempotency_key": None}, user_scoped=False
    )
    assert "case status when 'queued' then 'failed' end" in sql
    assert "idempotency_key = %(idempotency_key)s" in sql
    assert "'running'" not in sql and "'cancelling'" not in sql


def test_set_error_code_never_moves_status_and_only_on_ended_jobs() -> None:
    sql = jobs_sql.SET_ERROR_CODE
    assert "status =" not in sql.split(" where ")[0]
    assert "status in ('succeeded', 'failed', 'cancelled', 'expired')" in sql
    assert "updated_at = %s" in sql


def test_request_cancel_clears_input_and_keeps_the_first_time() -> None:
    sql = jobs_sql.transition_sql(
        "cancel", {"cancel_requested_at": 1, "input": None}, user_scoped=True
    )
    assert "input = %(input)s" in sql
    assert "cancel_requested_at = coalesce(cancel_requested_at, %(cancel_requested_at)s)" in sql


def test_heartbeat_only_beats_for_the_claimed_seq() -> None:
    assert "status in ('running', 'cancelling') and enqueue_seq = %s" in jobs_sql.HEARTBEAT


def test_reaper_updates_are_guarded_by_the_seq_it_read() -> None:
    sql = jobs_sql.transition_sql("requeue", {}, user_scoped=False, seq_guard=True)
    assert "enqueue_seq = %(if_seq)s" in sql.split(" where ")[1]
    assert "if_seq" not in jobs_sql.transition_sql("requeue", {}, user_scoped=False)
    assert "status = 'queued' and enqueue_seq = %s" in jobs_sql.REENQUEUE
    assert "updated_at = %s" in jobs_sql.REENQUEUE


def test_requeue_moves_the_job_to_a_new_seq_in_the_same_update() -> None:
    sql = jobs_sql.transition_sql("requeue", {"heartbeat_at": 1}, user_scoped=False, seq_guard=True)
    sets, where = sql.split(" where ")
    assert "enqueue_seq = enqueue_seq + 1" in sets
    assert "enqueue_seq = %(if_seq)s" in where  # compared with the seq before the bump
    for event in ("resume", "unresume", "fail", "pause", "cancel"):
        assert "enqueue_seq + 1" not in jobs_sql.transition_sql(event, {}, user_scoped=False)


def test_mark_enqueued_only_touches_a_queued_job() -> None:
    assert "where id = %s and status = 'queued'" in jobs_sql.MARK_ENQUEUED


def test_session_mismatches_look_at_recently_ended_jobs_only() -> None:
    ended, paused = jobs_sql.SESSION_MISMATCHES.split(" or (")
    assert "j.finished_at < %(ended_before)s and j.finished_at >= %(ended_after)s" in ended
    assert "ended_after" not in paused  # a paused job has no finished_at


def test_leftover_checkpoints_need_an_ended_job_and_session() -> None:
    sql = jobs_sql.LEFTOVER_CHECKPOINTS
    assert "j.status = ANY(%s) and s.status = ANY(%s)" in sql and "limit 100" in sql
