"""PgPhotoRepo: every statement is scoped to the calling user; deletes never cross users."""

from app.adapters.db.photo_repo import PgPhotoRepo
from tests.fakes.recording_pool import RecordingPool

UID = "11111111-1111-1111-1111-111111111111"
ROW = {"id": "p1", "storage_path": "u/p1/photo.webp", "width": 600, "height": 600, "sha256": "h"}
NEW = {**ROW, "id": "p2"}


def test_current_reads_through_the_default_profile() -> None:
    pool = RecordingPool(rows=[ROW])
    assert PgPhotoRepo(pool).current(UID) == ROW
    [(sql, params)] = pool.log
    assert "master_profiles" in sql and "is_default" in sql and params == {"user_id": UID}


def test_current_is_none_without_a_photo() -> None:
    assert PgPhotoRepo(RecordingPool()).current(UID) is None


def test_replace_inserts_attaches_and_removes_the_previous_row() -> None:
    pool = RecordingPool(rows=[ROW])
    previous = PgPhotoRepo(pool).replace(UID, NEW)
    assert previous == ROW
    statements = [sql for sql, _ in pool.log]
    assert "insert into public.photos" in statements[1]
    assert "photo_id = excluded.photo_id" in statements[2]
    assert statements[3].startswith("delete from public.photos")
    for sql, params in pool.log:
        assert params["user_id"] == UID, sql


def test_replace_with_no_previous_photo_deletes_nothing() -> None:
    pool = RecordingPool()
    assert PgPhotoRepo(pool).replace(UID, NEW) is None
    assert not any(sql.startswith("delete") for sql, _ in pool.log)


def test_clear_detaches_then_deletes_only_this_users_row() -> None:
    pool = RecordingPool(rows=[ROW])
    assert PgPhotoRepo(pool).clear(UID) == ROW
    assert "photo_id = null" in pool.log[1][0]
    delete_sql, params = pool.log[2]
    assert delete_sql.startswith("delete") and "user_id = %(user_id)s" in delete_sql
    assert params == {"id": "p1", "user_id": UID}


def test_clear_without_photo_does_nothing() -> None:
    pool = RecordingPool()
    assert PgPhotoRepo(pool).clear(UID) is None
    assert len(pool.log) == 1
