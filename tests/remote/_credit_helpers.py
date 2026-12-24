"""Helpers for the M5 remote credit suite: rows, the real app wiring, and lock-step races.

Credit tables are only ever read here; they are written by the SQL functions (through the app's
repositories or the helpers in _helpers.py).
"""

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.adapters.db.checkpointer_pg import PostgresCheckpointerFactory
from app.adapters.db.pool import make_pool
from app.adapters.db.template_repo import PgTemplateRepo
from app.config.db_settings import DbSettings
from app.config.settings import AppSettings
from app.container import Container
from app.domain.common import uuid7
from app.ports.credits import NewSession
from tests.fakes.fake_blob_storage import FakeBlobStorage
from tests.fakes.fake_pipeline import FakePipeline
from tests.fakes.fake_render_service import FakeRenderService
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.remote._env import RemoteEnv
from tests.remote._helpers import Conn, scalar

WIDE_POOL_SIZE = 6
# cv_sessions columns a test may set at insert. updated_at has a BEFORE UPDATE trigger only,
# so an old value can be given here and nowhere else.
_SESSION_COLUMNS = frozenset(
    {
        "awaiting_kind",
        "template_id",
        "paid_tier",
        "price_credits",
        "tailored_cv",
        "created_at",
        "updated_at",
    }
)


def insert_session_row(conn: Conn, uid: str, status: str, **columns: Any) -> str:
    assert set(columns) <= _SESSION_COLUMNS, sorted(columns)
    sid = uuid7()
    values: dict[str, Any] = {"id": sid, "user_id": uid, "status": status} | columns
    if "tailored_cv" in values:
        values["tailored_cv"] = Jsonb(values["tailored_cv"])
    names = ", ".join(values)  # fixed identifiers only (asserted above)
    marks = ", ".join(f"%({name})s" for name in values)
    conn.execute(f"insert into public.cv_sessions ({names}) values ({marks})", values)  # noqa: S608
    return sid


def new_session(uid: str, price: int = 8) -> NewSession:
    return NewSession(
        user_id=uid,
        session_id=uuid7(),
        jd_text="m5test jd",
        source_cv={"full_name": "M5 Test"},
        options={"cover_letter": False},
        template_id="classic",
        paid_tier="standard",
        price_credits=price,
    )


def session_row(conn: Conn, sid: str) -> dict[str, Any] | None:
    row = conn.execute("select * from public.cv_sessions where id = %s", (sid,)).fetchone()
    return dict(row) if row else None


def session_count(conn: Conn, uid: str) -> int:
    return int(scalar(conn, "select count(*) from public.cv_sessions where user_id = %s", (uid,)))


def reservations(conn: Conn, uid: str) -> list[dict[str, Any]]:
    sql = (
        "select id::text as id, session_id::text as session_id, amount, captured, status "
        "from public.credit_reservations where user_id = %s order by created_at, id"
    )
    return [dict(r) for r in conn.execute(sql, (uid,)).fetchall()]


def ledger_rows(conn: Conn, uid: str) -> list[dict[str, Any]]:
    sql = (
        "select id, kind, delta_balance, delta_held, reservation_id::text as reservation_id, "
        "session_id::text as session_id, idempotency_key, reason, created_at "
        "from public.credit_ledger where user_id = %s order by id"
    )
    return [dict(r) for r in conn.execute(sql, (uid,)).fetchall()]


def app_container(pool: ConnectionPool, env: RemoteEnv, **overrides: Any) -> Container:
    """The app's own wiring on the dev database; no LLM, Storage or PDF engine.

    Never close() it: the pool belongs to the fixture."""
    defaults: dict[str, Any] = {
        "pool": pool,
        "templates": PgTemplateRepo(pool),  # the m5test-* rows live in the database
        "pipeline": FakePipeline(),
        "storage": FakeBlobStorage(),
        "pdf_factory": FakePdfRenderer,
        "checkpointer": PostgresCheckpointerFactory(env.db_dsn, pool),
    }
    c = Container(AppSettings(_env_file=None, env="test"), **(defaults | overrides))
    if "render_service" not in overrides:
        # No PDF engine here, and the m5test-* templates are not in the registry: record a render
        # row in the real renders table through a stand-in service.
        c._render_service = FakeRenderService(c.renders, c.storage)  # type: ignore[assignment]
    return c


@contextmanager
def wide_pool(env: RemoteEnv) -> Iterator[ConnectionPool]:
    """The app's pool with room for concurrent callers, warmed so a race starts level.

    With backend_conn and backend_pool this stays under the session pooler's client cap."""
    pool = make_pool(DbSettings(dsn=env.db_dsn, connect_timeout_s=10, pool_max=WIDE_POOL_SIZE))
    pool.open(wait=True, timeout=15)
    try:
        held = [pool.getconn() for _ in range(WIDE_POOL_SIZE)]
        for conn in held:
            pool.putconn(conn)
        yield pool
    finally:
        pool.close()


# ─── Races ───────────────────────────────────────────────────────────────────────


def run_together(n: int, fn: Callable[[int], Any]) -> list[Any]:
    """fn(i) on n threads released at once; returns each result or the exception raised.

    Unlike run_parallel() it opens no connections: fn works through its own pool."""
    gate = threading.Barrier(n, timeout=30)

    def worker(i: int) -> Any:
        gate.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as executor:
        futures = [executor.submit(worker, i) for i in range(n)]
    return [f.exception() or f.result() for f in futures]


# A bigint advisory key shows in pg_locks as its two halves (classid high, objid low).
_WAITERS = (
    "select count(*) from pg_locks where locktype = 'advisory' and not granted and objsubid = 1 "
    "and ((classid::bigint << 32) | objid::bigint) = hashtextextended(%s::text, %s::bigint)"
)


def waiters(conn: Conn, text: str, seed: int) -> int:
    return int(scalar(conn, _WAITERS, (text, seed)))


def race_behind_lock(conn: Conn, text: str, seed: int, calls: list[Callable[[], Any]]) -> list[Any]:
    """Hold the advisory lock the code under test takes, start the calls one by one until each
    is queued on it, then release: they run in list order. A call that does not take the lock
    fails here. Returns each call's result, or the exception it raised."""
    with ThreadPoolExecutor(max_workers=len(calls)) as executor:
        futures: list[Future[Any]] = []
        conn.execute(
            "select pg_advisory_lock(hashtextextended(%s::text, %s::bigint))", (text, seed)
        )
        try:
            for queued, call in enumerate(calls, start=1):
                futures.append(executor.submit(call))
                deadline = time.monotonic() + 10
                while waiters(conn, text, seed) < queued:
                    assert not futures[-1].done(), "the call did not wait for the lock"
                    assert time.monotonic() < deadline, "the call never reached the lock"
                    time.sleep(0.05)
        finally:
            conn.execute(
                "select pg_advisory_unlock(hashtextextended(%s::text, %s::bigint))", (text, seed)
            )
        done, _ = wait(futures, timeout=30)
        assert len(done) == len(futures), "a call is still blocked"
    return [f.exception() or f.result() for f in futures]
