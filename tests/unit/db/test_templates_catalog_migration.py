"""The templates catalogue migration is generated from the manifests and must stay in step."""

from pathlib import Path

import pglast

from app.rendering.catalog_sql import render_sql
from app.rendering.registry import load_registry

MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261224000000_templates_catalog.sql"
)


def test_migration_matches_the_manifests() -> None:
    have = MIGRATION.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert have == render_sql(load_registry()), "run scripts/sync_templates_sql.py"


def test_migration_parses_and_is_additive() -> None:
    statements = pglast.parse_sql(MIGRATION.read_text(encoding="utf-8"))
    kinds = [type(s.stmt).__name__ for s in statements]
    assert kinds == ["AlterTableStmt", "InsertStmt", "UpdateStmt"]  # no drops, no deletes


def test_migration_lists_twelve_rows_and_retires_the_old_ids() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.count("::jsonb") == 12
    assert "where id in ('creative', 'modern', 'trades')" in sql
    assert "'tech-sidebar'" in sql and "'bangla-first'" in sql


def test_migration_follows_the_start_functions() -> None:
    names = sorted(p.name for p in MIGRATION.parent.glob("*.sql"))
    assert names.index("20261222000000_start_functions.sql") < names.index(MIGRATION.name)
