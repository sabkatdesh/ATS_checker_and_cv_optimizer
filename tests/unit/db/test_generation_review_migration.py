"""The review columns: additive, safe to run twice, and no new access."""

import pglast
from pglast import ast

from tests.unit.db.sqlscan import MIGRATIONS_DIR, strip_comments

MIGRATION = MIGRATIONS_DIR / "20261226000000_generation_review.sql"
COLUMNS = {"ai_cv", "evidence", "review_rev", "open_claims", "undelivered_credits"}


def _statements():
    return [s.stmt for s in pglast.parse_sql(MIGRATION.read_text(encoding="utf-8"))]


def test_migration_runs_twice_and_adds_no_grants() -> None:
    alter, index = _statements()  # nothing else: no grants, policies, drops or data changes
    assert isinstance(alter, ast.AlterTableStmt)
    assert {c.def_.colname for c in alter.cmds} == COLUMNS
    assert all(c.missing_ok for c in alter.cmds)  # add column if not exists
    assert isinstance(index, ast.IndexStmt)
    assert index.if_not_exists and index.unique
    assert index.idxname == "jobs_one_active_letter_per_session"


def test_one_live_letter_job_per_session() -> None:
    sql = " ".join(strip_comments(MIGRATION.read_text(encoding="utf-8")).split())
    assert "on public.jobs (session_id)" in sql
    assert "kind = 'cover_letter' and status in ('queued', 'running', 'cancelling')" in sql


def test_migration_follows_the_templates_catalogue() -> None:
    names = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    assert names.index("20261224000000_templates_catalog.sql") < names.index(MIGRATION.name)
