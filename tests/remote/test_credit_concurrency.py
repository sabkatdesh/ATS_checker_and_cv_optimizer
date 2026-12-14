"""A same-key race on credits_reserve (overdraw races: test_credit_race.py). Separate
connections per thread, released together by a barrier."""

from tests.remote._helpers import (
    Conn,
    assert_invariant,
    grant,
    insert_session,
    new_key,
    reserve,
    run_parallel,
    scalar,
)


def test_concurrent_same_key_reserve_yields_one_reservation(user_a, backend_conn: Conn, dsn):
    uid = user_a.id
    grant(backend_conn, uid, 100, new_key("race-fund"))
    sid = insert_session(backend_conn, uid)
    key = new_key("race-same")
    results = run_parallel(8, dsn, lambda conn, _i: reserve(conn, uid, sid, 10, key))
    assert not [r for r in results if isinstance(r, BaseException)]
    assert len(set(results)) == 1  # every caller got the one reservation id
    count = scalar(
        backend_conn, "select count(*) from public.credit_reservations where user_id = %s", (uid,)
    )
    assert count == 1
    assert assert_invariant(backend_conn, uid) == (100, 10)
