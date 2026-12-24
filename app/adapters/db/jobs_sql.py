# ruff: noqa: S608  (statements are assembled only from module constants; values are bound)
"""SQL text for the jobs table. Every user-path query carries `user_id = %s`; values are bound."""

from app.domain.jobs.status import TERMINAL
from app.domain.jobs.transitions import JobEvent, next_status, sources
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.jobs import SEQ_BUMPING_EVENTS, TRANSITION_FIELDS

COLUMNS = (
    "j.id::text as id, j.session_id::text as session_id, j.user_id::text as user_id, j.kind, "
    "j.status, j.stage, j.attempt, j.enqueue_seq, j.event_seq, j.refund_progress, "
    "j.heartbeat_at, j.cancel_requested_at, j.expires_at, j.error_code, "
    "j.reservation_id::text as reservation_id, j.result, j.input, j.idempotency_key, "
    "j.created_at, j.enqueued_at, j.started_at, j.finished_at"
)
_RET = " returning " + COLUMNS.replace("j.", "")
_SELECT = f"select {COLUMNS} from public.jobs j"

GET = f"{_SELECT} where j.user_id = %s and j.id = %s"
FOR_SESSION = f"{_SELECT} where j.user_id = %s and j.session_id = %s and j.kind = 'generate'"
LETTER_FOR_SESSION = (
    f"{_SELECT} where j.user_id = %s and j.session_id = %s and j.kind = 'cover_letter' "
    "order by j.created_at desc limit 1"
)
GET_ANY = f"{_SELECT} where j.id = %s"

INSERT = (
    "insert into public.jobs (id, session_id, user_id, kind, status, stage, attempt, enqueue_seq, "
    "event_seq, refund_progress, heartbeat_at, cancel_requested_at, expires_at, error_code, "
    "reservation_id, result, input, idempotency_key, enqueued_at, started_at, finished_at, "
    "created_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
    "%s, %s, %s, %s, coalesce(%s, now()))"
)

CREATE_LIMITED = "select created, oldest from public.create_limited_job(%s, %s, %s, %s)"

CLAIM = (
    "update public.jobs set status = %s, attempt = attempt + 1, started_at = %s, "
    "heartbeat_at = %s, updated_at = %s where id = %s and status = ANY(%s) and enqueue_seq = %s"
    + _RET
)
MARK_ENQUEUED = (
    "update public.jobs set enqueue_seq = enqueue_seq + 1, enqueued_at = %s, updated_at = %s "
    "where id = %s and status = 'queued' returning enqueue_seq"
)
REENQUEUE = (
    "update public.jobs set enqueue_seq = enqueue_seq + 1, enqueued_at = %s, updated_at = %s "
    "where id = %s and status = 'queued' and enqueue_seq = %s returning enqueue_seq"
)
# A note on an ended job (e.g. a success whose delivery was lost); never moves its status.
SET_ERROR_CODE = (
    "update public.jobs set error_code = %s, updated_at = %s "
    "where id = %s and status in ('succeeded', 'failed', 'cancelled', 'expired')"
)
HEARTBEAT = (
    "update public.jobs set heartbeat_at = %s, updated_at = %s "
    "where id = %s and status in ('running', 'cancelling') and enqueue_seq = %s"
)
# greatest over the ordinal of the high-water mark; stage is only overwritten when given.
SET_PROGRESS = (
    "update public.jobs set stage = coalesce(%s, stage), updated_at = %s, "
    "refund_progress = (array['not_analysed', 'analysed', 'rewrite_started'])["
    "greatest(array_position(array['not_analysed', 'analysed', 'rewrite_started'], "
    "refund_progress), coalesce(array_position(array['not_analysed', 'analysed', "
    "'rewrite_started'], %s), 1))] where id = %s"
)

STALE_RUNNING = (
    f"{_SELECT} where j.status in ('running', 'cancelling') and j.heartbeat_at < %s "
    "order by j.heartbeat_at"
)
QUEUED_SINCE = (
    f"{_SELECT} where j.status = 'queued' and coalesce(j.enqueued_at, j.created_at) < %s "
    "order by j.created_at"
)
AWAITING_EXPIRED = (
    f"{_SELECT} where j.status = 'awaiting_input' and j.expires_at <= %s order by j.expires_at"
)
CANCELLING_SINCE = (
    f"{_SELECT} where j.status = 'cancelling' and j.cancel_requested_at < %s "
    "order by j.cancel_requested_at"
)
TERMINAL_HELD = (
    f"{_SELECT} join public.credit_reservations r on r.id = j.reservation_id "
    "where j.status = ANY(%s) and j.finished_at < %s and r.status = 'held' "
    "order by j.finished_at"
)
# heartbeat_at of a paused job is its worker's last beat, or the resume that was undone. The
# lower bound keeps the every-minute scan of ended jobs small.
SESSION_MISMATCHES = (
    f"{_SELECT} join public.cv_sessions s on s.id = j.session_id "
    "where (j.status = ANY(%(ended)s) and j.finished_at < %(ended_before)s "
    "and j.finished_at >= %(ended_after)s and s.status <> ALL(%(session_ended)s)) "
    "or (j.status = 'awaiting_input' and s.status <> 'awaiting_input' "
    "and coalesce(j.heartbeat_at, j.created_at) < %(alive_before)s) "
    "order by j.created_at"
)
FOR_HOLDS = f"{_SELECT} where j.reservation_id = ANY(%s::uuid[]) or j.session_id = ANY(%s::uuid[])"
LEFTOVER_CHECKPOINTS = (
    f"{_SELECT} join public.cv_sessions s on s.id = j.session_id "
    "where j.status = ANY(%s) and s.status = ANY(%s) "
    "and j.finished_at >= %s and j.finished_at < %s "
    "and exists (select 1 from lg.checkpoints k where k.thread_id = j.session_id::text) "
    "order by j.finished_at limit 100"
)

COUNT_CAP = (
    "select count(*) as n from public.jobs where user_id = %s and kind = 'generate' "
    "and status = ANY(%s)"
)
CREATED_SINCE = (
    "select count(*) as n, min(created_at) as oldest from public.jobs "
    "where user_id = %s and created_at >= %s"
)
TAKE_RESULT = (
    "with old as (select id, result from public.jobs where user_id = %s and id = %s "
    "and result is not null for update) "
    "update public.jobs j set result = null, updated_at = %s from old where j.id = old.id "
    "returning old.result as result"
)
CLEAR_RESULTS = (
    "update public.jobs set result = null, updated_at = %s "
    "where result is not null and finished_at < %s"
)

TERMINAL_LIST = sorted(TERMINAL)
SESSION_TERMINAL_LIST = sorted(TERMINAL_STATUSES)


def transition_sql(
    event: JobEvent, fields: dict[str, object], *, user_scoped: bool, seq_guard: bool = False
) -> str:
    """Conditional UPDATE: only rows whose status can take `event`, status set by source."""
    unknown = sorted(set(fields) - TRANSITION_FIELDS)
    if unknown:
        raise ValueError(f"jobs columns not settable by transition: {', '.join(unknown)}")
    src = sorted(sources(event))
    cases = " ".join(f"when '{s}' then '{next_status(s, event)}'" for s in src)
    finals = ", ".join(f"'{s}'" for s in src if next_status(s, event) in TERMINAL)
    sets = [f"status = case status {cases} end", "updated_at = %(now)s"]
    if event in SEQ_BUMPING_EVENTS:  # the WHERE below still sees the old value
        sets.append("enqueue_seq = enqueue_seq + 1")
    if finals:
        sets.append(
            f"finished_at = case when status in ({finals}) then %(now)s else finished_at end"
        )
    for col in fields:  # whitelisted above: never input
        if col == "cancel_requested_at":  # the first request time stands
            sets.append(f"{col} = coalesce({col}, %({col})s)")
        else:
            sets.append(f"{col} = %({col})s")
    where = "id = %(job_id)s and status = ANY(%(sources)s)"
    if user_scoped:
        where += " and user_id = %(user_id)s"
    if seq_guard:
        where += " and enqueue_seq = %(if_seq)s"
    # Column names come only from the TRANSITION_FIELDS whitelist above, never from input.
    return f"update public.jobs set {', '.join(sets)} where {where}{_RET}"
