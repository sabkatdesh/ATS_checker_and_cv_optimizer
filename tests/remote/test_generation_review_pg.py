"""The finished-CV queries on the real database: review columns, letter orders, old renders."""

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.db.jobs_repo import PgJobsRepo
from app.adapters.db.letter_start_repo import PgLetterStartRepo
from app.adapters.db.render_repo import PgRenderRepo
from app.adapters.db.session_repo import PgSessionRepo
from app.domain.common import uuid7
from app.domain.jobs.errors import LetterInProgress
from app.ports.jobs import FIRST_SEQ, JobRow
from tests.remote._credit_helpers import reservations
from tests.remote._helpers import Conn, assert_invariant, grant, insert_session, new_key


def _letter_job(uid: str, sid: str) -> JobRow:
    now = datetime.now(UTC)
    return JobRow(
        id=uuid7(),
        session_id=sid,
        user_id=uid,
        kind="cover_letter",
        status="queued",
        enqueue_seq=FIRST_SEQ,
        input={"tone": "formal", "length": "short"},
        created_at=now,
        enqueued_at=now,
    )


def test_review_columns_round_trip(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    sid = insert_session(backend_conn, uid, status="succeeded")
    repo = PgSessionRepo(backend_pool)
    report = {"claims": [], "note": "বাংলা"}

    repo.update(
        uid,
        sid,
        ai_cv={"full_name": "M9 Test"},
        evidence={"jd": {"title": "Nurse"}},
        trust_report=report,
        accent="#112233",
        locale="bn",
        undelivered_credits=3,
    )
    assert repo.update_if_rev(uid, sid, 0, accepted_changes={"v": 1}, open_claims=2, review_rev=1)
    assert not repo.update_if_rev(uid, sid, 0, open_claims=9, review_rev=1)

    row = repo.get(uid, sid)
    assert row is not None
    assert (row.ai_cv, row.evidence, row.trust_report) == (
        {"full_name": "M9 Test"},
        {"jd": {"title": "Nurse"}},
        report,
    )
    assert (row.accepted_changes, row.open_claims, row.review_rev) == ({"v": 1}, 2, 1)
    assert (row.accent, row.locale, row.undelivered_credits) == ("#112233", "bn", 3)


def test_history_pages_follow_the_cursor(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    made = {insert_session(backend_conn, uid, status="succeeded") for _ in range(3)}
    repo = PgSessionRepo(backend_pool)

    first = repo.list_for_user(uid, limit=2)
    rest = repo.list_for_user(uid, limit=2, before=(first[-1].created_at, first[-1].id))

    assert [len(first), len(rest)] == [2, 1]
    assert {r.id for r in [*first, *rest]} == made


def test_letter_order_holds_once_and_refuses_a_second(
    user_a, backend_conn: Conn, backend_pool
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 20, new_key("m9-letter"))
    sid = insert_session(backend_conn, uid, status="succeeded")
    orders, jobs = PgLetterStartRepo(backend_pool), PgJobsRepo(backend_pool)
    job = _letter_job(uid, sid)

    started = orders.start(job, 5, 100)
    with pytest.raises(LetterInProgress):
        orders.start(_letter_job(uid, sid), 5, 100)

    assert started.available == 15
    found = jobs.letter_for_session(uid, sid)
    assert found is not None
    assert (found.id, found.kind, found.status) == (job.id, "cover_letter", "queued")
    assert [r["status"] for r in reservations(backend_conn, uid)] == ["held"]
    assert assert_invariant(backend_conn, uid) == (20, 5)


def test_only_old_spare_renders_are_prunable(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    sid = insert_session(backend_conn, uid, status="succeeded")
    renders, sessions = PgRenderRepo(backend_pool), PgSessionRepo(backend_pool)
    ids = [
        renders.add_render(
            uid,
            sid,
            {
                "content_hash": f"m9test-{sid}-{n}",
                "template_id": "classic",
                "template_version": "1",
                "pdf_path": f"{uid}/{sid}/{n}.pdf",
                "pages": [],
                "thumbnail_path": f"{uid}/{sid}/{n}.png",
                "page_count": 1,
                "render_ms": 1,
                "warnings": [],
            },
        )
        for n in range(5)
    ]
    sessions.update(uid, sid, current_render_id=ids[0])
    later = datetime.now(UTC) + timedelta(hours=1)

    spare = {row["id"] for row in renders.prunable(later, 3, 1000)} & set(ids)

    assert spare == {ids[1]}  # ids[0] is current, the three newest are kept
    yesterday = datetime.now(UTC) - timedelta(days=1)
    assert not set(ids) & {row["id"] for row in renders.prunable(yesterday, 3, 1000)}
    assert not renders.delete_render(ids[0])
    assert renders.delete_render(ids[1])
