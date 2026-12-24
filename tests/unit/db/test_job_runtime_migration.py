"""Static checks for the M6 job runtime migration (columns, check, indexes, safety)."""

import re

import pglast
import pytest

from tests.unit.db import sqlscan

NAME = "20261218000000_job_runtime.sql"
PATH = sqlscan.MIGRATIONS_DIR / NAME


def _sql() -> str:
    assert PATH.is_file(), f"{NAME} is missing"
    return PATH.read_text(encoding="utf-8")


def _stmts() -> list:
    return [r.stmt for r in pglast.parse_sql(_sql())]


def _added_columns() -> dict[str, object]:
    cols = {}
    for stmt in _stmts():
        if type(stmt).__name__ != "AlterTableStmt":
            continue
        assert stmt.relation.relname == "jobs"
        for cmd in stmt.cmds:
            if cmd.subtype.name == "AT_AddColumn":
                cols[cmd.def_.colname] = cmd.def_
    return cols


def _type_name(col) -> str:
    return col.typeName.names[-1].sval


def test_migration_parses():
    assert pglast.parse_sql(_sql())


def test_adds_runtime_columns():
    cols = _added_columns()
    expected = {
        "enqueue_seq": "int4",
        "event_seq": "int4",
        "enqueued_at": "timestamptz",
        "refund_progress": "text",
        "input": "jsonb",
        "result": "jsonb",
        "updated_at": "timestamptz",
    }
    assert {k: _type_name(v) for k, v in cols.items()} == expected
    not_null = {
        k
        for k, v in cols.items()
        if v.is_not_null or any(c.contype.name == "CONSTR_NOTNULL" for c in v.constraints or ())
    }
    assert not_null == {"enqueue_seq", "event_seq", "refund_progress", "updated_at"}


def test_every_added_column_is_idempotent():
    adds = re.findall(r"add\s+column[^,;]*", sqlscan.strip_comments(_sql()), re.I)
    assert len(adds) == 7 and all("if not exists" in a.lower() for a in adds)


def test_refund_progress_check_values():
    sql = " ".join(sqlscan.strip_comments(_sql()).split())
    m = re.search(r"refund_progress text not null default '(\w+)' check \(([^;]*?)\)\s*[,;]", sql)
    assert m, "refund_progress column with check not found"
    assert m.group(1) == "not_analysed"
    assert set(re.findall(r"'(\w+)'", m.group(2))) == {
        "not_analysed",
        "analysed",
        "rewrite_started",
    }


def test_session_id_nullable_with_kind_check():
    sql = " ".join(sqlscan.strip_comments(_sql()).split())
    assert re.search(r"alter column session_id drop not null", sql, re.I)
    assert "check ((kind = 'import_profile') or session_id is not null)" in sql


def test_one_generate_per_session_index():
    sql = " ".join(sqlscan.strip_comments(_sql()).split())
    assert re.search(
        r"create unique index if not exists jobs_one_generate_per_session "
        r"on public\.jobs \(session_id\) where kind = 'generate'",
        sql,
    )


def test_awaiting_expiry_index():
    sql = " ".join(sqlscan.strip_comments(_sql()).split())
    assert re.search(
        r"create index if not exists jobs_awaiting_expiry_idx "
        r"on public\.jobs \(expires_at\) where status = 'awaiting_input'",
        sql,
    )


@pytest.mark.parametrize(
    "index",
    [
        "job_events_created_idx on public.job_events (created_at);",
        "jobs_finished_idx on public.jobs (finished_at) where finished_at is not null;",
        "credit_reservations_held_idx on public.credit_reservations (created_at) "
        "where status = 'held';",
    ],
)
def test_reaper_scan_indexes(index):
    sql = " ".join(sqlscan.strip_comments(_sql()).split())
    assert f"create index if not exists {index}" in sql


def test_every_index_can_be_created_twice():
    stmts = [s for s in _stmts() if type(s).__name__ == "IndexStmt"]
    assert len(stmts) == 5 and all(s.if_not_exists for s in stmts)


@pytest.mark.parametrize("word", ["drop table", "drop column", "truncate", "delete from"])
def test_no_destructive_statements(word):
    assert word not in " ".join(sqlscan.strip_comments(_sql()).lower().split())


def test_file_is_not_older_than_the_last_migration():
    names = [n for n, _ in sqlscan.load_migrations()]
    assert NAME in names and names[-1] >= NAME  # later migrations (templates catalogue) follow it
