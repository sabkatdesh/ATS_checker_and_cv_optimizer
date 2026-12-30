"""The app waits for a database at least as new as the newest migration."""

from pathlib import Path

from app.config.schema_version import EXPECTED_SCHEMA

MIGRATIONS = sorted(Path("supabase/migrations").glob("*.sql"))


def test_the_newest_migration_sets_the_version_the_app_expects() -> None:
    newest = MIGRATIONS[-1]
    stamp = newest.name.split("_")[0]
    text = newest.read_text(encoding="utf-8").lower()
    assert "function public.schema_version()" in text
    assert f"'{stamp}'" in text
    assert EXPECTED_SCHEMA == stamp


def test_only_the_backend_may_ask_for_the_version() -> None:
    text = MIGRATIONS[-1].read_text(encoding="utf-8").lower()
    assert "revoke all on function public.schema_version() from public, anon, authenticated" in text
    assert "grant execute on function public.schema_version() to app_backend" in text
