import psycopg
import psycopg_pool
import pytest

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.errors import DbConflict, DbFailure, DbUnavailable
from app.domain.credits.errors import AlreadySettled, CreditsRejected, InsufficientCredits

CODES = [
    "INVALID_IDEMPOTENCY_KEY",
    "INVALID_USER",
    "INVALID_SESSION",
    "INVALID_AMOUNT",
    "INVALID_KIND",
    "INVALID_TIER",
    "INVALID_RESERVATION",
    "IDEMPOTENCY_MISMATCH",
    "RESERVATION_NOT_FOUND",
    "LEDGER_IMMUTABLE",
]


def _raised(exc: Exception, **kwargs):
    with map_credit_errors(**kwargs):
        raise exc


@pytest.mark.parametrize("code", CODES)
def test_p0001_code_is_rejected_with_that_code(code):
    with pytest.raises(CreditsRejected) as ei:
        _raised(psycopg.errors.RaiseException(f"{code}\nCONTEXT:  PL/pgSQL function x"))
    assert ei.value.code == code
    assert str(ei.value) == code


def test_insufficient_credits_carries_the_required_amount():
    with pytest.raises(InsufficientCredits) as ei:
        _raised(psycopg.errors.RaiseException("INSUFFICIENT_CREDITS"), required=13)
    assert ei.value.required == 13


@pytest.mark.parametrize("settling", [False, True])
def test_reservation_settled_is_already_settled(settling):
    with pytest.raises(AlreadySettled):
        _raised(psycopg.errors.RaiseException("RESERVATION_SETTLED"), settling=settling)


def test_unique_violation_inside_settle_is_already_settled():
    with pytest.raises(AlreadySettled):
        _raised(psycopg.errors.UniqueViolation("duplicate key"), settling=True)


def test_unique_violation_elsewhere_is_a_conflict():
    with pytest.raises(DbConflict):
        _raised(psycopg.errors.UniqueViolation("duplicate key"))


def test_free_text_exception_never_leaks_into_the_code():
    with pytest.raises(CreditsRejected) as ei:
        _raised(psycopg.errors.RaiseException("password=hunter2 is wrong"))
    assert ei.value.code == "REJECTED"


@pytest.mark.parametrize(
    ("exc", "mapped"),
    [
        (psycopg.OperationalError("dsn"), DbUnavailable),
        (psycopg_pool.PoolTimeout("dsn"), DbUnavailable),
        (psycopg.errors.ForeignKeyViolation("fk"), DbConflict),
        (psycopg.ProgrammingError("sql"), DbFailure),
    ],
)
def test_other_errors_go_to_the_db_mapper(exc, mapped):
    with pytest.raises(mapped):
        _raised(exc, settling=True)


def test_non_database_errors_pass_through():
    with pytest.raises(KeyError):
        _raised(KeyError("x"))
