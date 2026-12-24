"""Static checks for the functions that start a job in one statement."""

import re

import pytest

from app.adapters.db.jobs_repo import _INSERT_ORDER
from tests.unit.db import sqlscan

NAME = "20261222000000_start_functions.sql"
FUNCTIONS = ("insert_job", "start_generation", "create_limited_job")
LOCK = "pg_advisory_xact_lock(hashtextextended(p_user::text, 0))"


def _flat() -> str:
    sql = (sqlscan.MIGRATIONS_DIR / NAME).read_text(encoding="utf-8")
    return " ".join(sqlscan.strip_comments(sql).split())


def _body(name: str) -> str:
    return _flat().split(f"function public.{name}(", 1)[1].split("$$;", 1)[0]


def test_file_is_not_older_than_the_last_migration() -> None:
    names = [n for n, _ in sqlscan.load_migrations()]
    assert NAME in names and names[-1] >= NAME  # later migrations (templates catalogue) follow it


def test_only_replaceable_functions_and_their_grants() -> None:
    assert _flat().count("create or replace function public.") == len(FUNCTIONS)
    rest = re.sub(r"create or replace function .*?\$\$.*?\$\$;", "", _flat())
    assert set(re.findall(r"(\w+) execute on function[^;]*;", rest)) == {"revoke", "grant"}
    assert rest.count(";") == 2 * len(FUNCTIONS)


@pytest.mark.parametrize("name", FUNCTIONS)
def test_least_privilege(name: str) -> None:
    head = _body(name).split("$$", 1)[0]
    assert "security invoker" in head and "set search_path = ''" in head
    on = rf"execute on function public\.{name}\([^)]*\)"
    assert re.search(rf"revoke {on} from public, anon, authenticated;", _flat())
    assert re.search(rf"grant {on} to app_backend, service_role;", _flat())


@pytest.mark.parametrize("name", FUNCTIONS[1:])
def test_counts_see_what_the_last_lock_holder_committed(name: str) -> None:
    """Only a volatile function takes a new snapshot per statement."""
    body = _body(name)
    assert " volatile " in body and " stable " not in body
    assert body.index(LOCK) < body.index("count(*)") < body.index("public.insert_job(")


def test_a_start_checks_every_limit_before_its_first_write() -> None:
    body = _body("start_generation")
    order = [
        LOCK,
        "'concurrency'",
        "'rate'",
        "'daily'",
        "insert into public.cv_sessions",
        "public.credits_reserve(",
        "public.insert_job(",
        "'started'",
    ]
    places = [body.index(step) for step in order]
    assert places == sorted(places)
    assert "exception when" not in body  # a refused hold must undo the session


def test_every_count_is_of_the_one_user() -> None:
    for name in FUNCTIONS[1:]:
        body = _body(name)
        assert body.count("count(*)") == body.count(".user_id = p_user") - body.count("balances b")


def test_the_job_insert_covers_every_column_the_repository_writes() -> None:
    columns = re.search(r"insert into public\.jobs \(([^)]*)\)", _body("insert_job"))
    assert columns is not None
    assert [c.strip() for c in columns.group(1).split(",")] == _INSERT_ORDER
