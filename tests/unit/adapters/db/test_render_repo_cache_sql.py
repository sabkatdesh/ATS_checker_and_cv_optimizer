"""PgRenderRepo cache methods: scoped to the user and session, hash unique, JSON columns bound."""

import pytest

from app.adapters.db.errors import DbConflict
from app.adapters.db.render_repo import PgRenderRepo
from tests.fakes.recording_pool import RecordingPool

U, S = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
ROW = {
    "content_hash": "h",
    "template_id": "classic",
    "template_version": 3,
    "pdf_path": "p.pdf",
    "pages": ["a.webp"],
    "thumbnail_path": "t.webp",
    "page_count": 1,
    "render_ms": 120,
    "warnings": [],
}


def test_find_is_scoped_to_user_and_session() -> None:
    pool = RecordingPool(rows=[{"id": "r1", **ROW}])
    assert PgRenderRepo(pool).find(U, S, "h")["id"] == "r1"
    [(sql, params)] = pool.log
    assert "user_id = %(user_id)s" in sql and "session_id = %(session_id)s" in sql
    assert params == {"user_id": U, "session_id": S, "content_hash": "h"}


def test_find_miss_is_none() -> None:
    assert PgRenderRepo(RecordingPool()).find(U, S, "h") is None


def test_add_render_inserts_once_and_reads_back_the_owners_row() -> None:
    pool = RecordingPool(rows=[{"id": "r9"}])
    assert PgRenderRepo(pool).add_render(U, S, ROW) == "r9"
    insert, reread = pool.log
    assert "on conflict (content_hash) do nothing" in insert[0]
    assert insert[1]["user_id"] == U and insert[1]["session_id"] == S
    assert "user_id = %(user_id)s" in reread[0]


def test_add_render_of_another_users_hash_is_a_conflict() -> None:
    with pytest.raises(DbConflict):
        PgRenderRepo(RecordingPool()).add_render(U, S, ROW)
