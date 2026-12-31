"""The daily cap holds when many people claim at once. Dev project only."""

from app.domain.common import uuid7
from tests.remote._helpers import Conn, run_parallel, scalar

CLAIM = "select public.claim_signup_bonus(%s, %s, null, 100, 1, 100, %s)"
TODAY = (
    "select coalesce(sum(count), 0) from public.signup_guards "
    "where bucket = 'all' and day = (now() at time zone 'utc')::date"
)
CLAIMERS, PLACES = 8, 3  # 8: the session pooler's client cap


def test_parallel_claims_never_pass_the_daily_cap(make_user, dsn, backend_conn: Conn) -> None:
    users = [make_user().id for _ in range(CLAIMERS)]
    ips = [f"ip:m10test-{uuid7()}" for _ in users]
    cap = int(scalar(backend_conn, TODAY)) + PLACES
    try:
        found = run_parallel(
            CLAIMERS, dsn, lambda conn, i: scalar(conn, CLAIM, (users[i], ips[i], cap))
        )
        assert sorted(map(str, found)) == ["granted"] * PLACES + ["pending_review"] * (
            CLAIMERS - PLACES
        )
    finally:
        backend_conn.execute("delete from public.signup_guards where bucket = any(%s)", (ips,))
