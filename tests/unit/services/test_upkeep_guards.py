"""What the daily jobs, the owner page and the export must not lose."""

import io
import json
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.adapters.db import admin_repo
from app.adapters.db.account_repo import PgAccountRepo
from app.adapters.db.retention_repo import PgRetentionRepo
from app.services.account import purge_due
from app.services.account_export import build_export

NOW = datetime(2026, 12, 31, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[3]


class Recorder:
    """A pool that keeps the SQL it was given."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    @contextmanager
    def connection(self):
        yield self

    def execute(self, sql, params=None):
        self.sql.append(" ".join(sql.split()))
        return self

    rowcount = 0

    def fetchall(self):
        return []


def test_cleanup_keeps_the_one_bonus_per_device_counters() -> None:
    db = Recorder()
    PgRetentionRepo(lambda: db).delete_signup_guards(NOW)
    assert "day <> date '1970-01-01'" in db.sql[0]


def test_owner_costs_keep_the_newest_calls_when_there_are_too_many() -> None:
    assert "order by created_at desc limit" in admin_repo._CALLS


def test_accounts_that_keep_failing_do_not_block_later_deletions() -> None:
    ids = [f"bad{i}" for i in range(5)] + ["good"]

    class Repo:
        def due_for_deletion(self, now, limit):
            return ids[:limit]

    def purge(user_id):
        if user_id.startswith("bad"):
            raise RuntimeError

    assert purge_due(Repo(), purge, NOW) == (1, 5)


def test_one_pass_deletes_at_most_five_accounts() -> None:
    class Repo:
        def due_for_deletion(self, now, limit):
            return [str(i) for i in range(20)][:limit]

    assert purge_due(Repo(), lambda _: None, NOW) == (5, 0)


def test_export_asks_for_the_answers_the_source_cv_and_the_photos() -> None:
    db = Recorder()
    PgAccountRepo(lambda: db).export_data("u1")
    asked = " | ".join(db.sql)
    assert "source_cv" in asked and "evidence" in asked and "public.photos" in asked
    assert all("user_id = %(user_id)s" in sql for sql in db.sql)


def test_export_holds_the_persons_own_photo_files_only() -> None:
    files: dict[str, bytes] = {"u1/a.jpg": b"photo", "u2/b.jpg": b"other"}
    stored: dict[str, bytes] = {}

    class Repo:
        def exports_since(self, user_id, since):
            return 0

        def export_data(self, user_id):
            return {"photos": [{"storage_path": "u1/a.jpg"}, {"storage_path": "u2/b.jpg"}]}

        def record_export(self, row, now):
            pass

    class Storage:
        def get(self, bucket, path):
            return files[path]

        def put(self, bucket, path, data, content_type):
            stored[path] = data

    path = build_export(Repo(), Storage(), "u1", NOW)
    archive = zipfile.ZipFile(io.BytesIO(stored[path]))
    assert archive.read("photo/a.jpg") == b"photo"
    assert "photo/b.jpg" not in archive.namelist()
    assert json.loads(archive.read("data.json"))["left_out"] == []


def test_the_production_check_accepts_the_roles_the_migrations_create() -> None:
    sql = (ROOT / "supabase/checks/production.sql").read_text("utf-8")
    assert "not rolbypassrls" not in sql  # app_backend is created with bypassrls
    assert "('service_role', 'public.credit_ledger', 'insert, truncate')" in sql


def test_a_restore_has_the_roles_a_supabase_dump_names() -> None:
    prelude = (ROOT / "deploy/ops/prelude.sql").read_text("utf-8")
    assert "'supabase_admin'" in prelude and "'postgres'" in prelude
    # Grants for roles a scratch database lacks would stop the restore.
    assert "--no-privileges" in (ROOT / "deploy/ops/restore.sh").read_text("utf-8")


def test_the_docs_cover_the_backup_role_the_lifecycle_rules_and_recovery() -> None:
    deployment = (ROOT / "docs/deployment.md").read_text("utf-8")
    recovery = (ROOT / "docs/database-recovery.md").read_text("utf-8")
    assert "create role backup_reader" in deployment and "bypassrls" in deployment
    assert "56 days" in deployment and "14 days" in deployment
    assert "Restore into a new project" in recovery
