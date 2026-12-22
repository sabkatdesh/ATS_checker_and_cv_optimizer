"""What the live tests read, set up and clean up directly on the dev database.

Only the two live users' rows are ever touched, and only rows that did not exist when the
session started. The ledger is append-only: its rows stay, and always agree with the balances.
"""

import statistics
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from app.ports.blob_storage import RENDERS_BUCKET, BlobStorage
from tests.live._env import LiveEnv
from tests.remote._credit_helpers import ledger_rows
from tests.remote._helpers import (
    Conn,
    assert_invariant,
    balance,
    connect_backend,
    grant,
    new_key,
    scalar,
)

_TABLES = ("cv_sessions", "jobs", "credit_reservations", "master_profiles")


@contextmanager
def admin_connection(live: LiveEnv) -> Iterator[Conn]:
    with connect_backend(live.admin_dsn, timeout_s=15) as conn:
        yield conn


class OneConnection:
    """A pool of the one open connection, for the app's repositories."""

    def __init__(self, conn: Conn) -> None:
        self._conn = conn

    @contextmanager
    def connection(self) -> Iterator[Conn]:
        yield self._conn


class LiveDb:
    def __init__(self, live: LiveEnv, admin: Conn, storage: BlobStorage) -> None:
        self._live, self.admin, self._storage = live, admin, storage
        self._since = scalar(admin, "select now()")
        self._before = {table: self._ids(table) for table in _TABLES}

    def _ids(self, table: str) -> set[str]:
        sql = f"select id::text as id from public.{table} where user_id = any(%s::uuid[])"  # noqa: S608
        return {r["id"] for r in self.admin.execute(sql, (self._live.users,)).fetchall()}

    def _new(self, table: str) -> list[str]:
        return sorted(self._ids(table) - self._before[table])

    # ─── setting up ──────────────────────────────────────────────────────────────

    def fund(self, user_id: str, available: int = 50) -> tuple[int, int]:
        """At least `available` credits to spend; returns (balance, held)."""
        total, held = balance(self.admin, user_id)
        if total - held < available:
            grant(self.admin, user_id, available - (total - held), new_key("m6-live"))
        return balance(self.admin, user_id)

    def give_profile(self, user_id: str, profile: dict[str, Any], save: Any) -> None:
        """A default master profile, unless the user already has one."""
        sql = "select 1 as x from public.master_profiles where user_id = %s and is_default"
        if self.admin.execute(sql, (user_id,)).fetchone() is None:
            save(user_id, profile)

    # ─── reading ─────────────────────────────────────────────────────────────────

    def job(self, job_id: str) -> dict[str, Any]:
        row = self.admin.execute("select * from public.jobs where id = %s", (job_id,)).fetchone()
        assert row is not None
        return dict(row)

    def set_job(self, job_id: str, **columns: Any) -> None:
        names = ", ".join(f"{name} = %({name})s" for name in columns)  # names from the tests
        values = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in columns.items()}
        sql = f"update public.jobs set {names} where id = %(job_id)s"  # noqa: S608
        assert self.admin.execute(sql, {**values, "job_id": job_id}).rowcount == 1

    def session(self, session_id: str) -> dict[str, Any]:
        sql = "select * from public.cv_sessions where id = %s"
        row = self.admin.execute(sql, (session_id,)).fetchone()
        assert row is not None
        return dict(row)

    def events(self, job_id: str) -> list[dict[str, Any]]:
        sql = "select seq, type, payload from public.job_events where job_id = %s order by seq"
        return [dict(r) for r in self.admin.execute(sql, (job_id,)).fetchall()]

    def count(self, table: str, user_id: str) -> int:
        assert table in {*_TABLES, "idempotency_keys"}
        sql = f"select count(*) as n from public.{table} where user_id = %s"  # noqa: S608
        row = self.admin.execute(sql, (user_id,)).fetchone()
        assert row is not None
        return int(row["n"])

    # ─── money ───────────────────────────────────────────────────────────────────

    def settlement(self, user_id: str, session_id: str) -> dict[str, int]:
        """What the session's one settlement did, as {kind: credits moved}. Fails unless the
        reservation was settled exactly once: one capture and/or one release of the rest."""
        rows = [r for r in ledger_rows(self.admin, user_id) if r["session_id"] == session_id]
        kinds = Counter(r["kind"] for r in rows)
        assert kinds["reserve"] == 1, kinds
        assert kinds["capture"] <= 1 and kinds["release"] <= 1, kinds
        assert kinds["capture"] + kinds["release"] >= 1, "never settled"
        assert sum(r["delta_held"] for r in rows) == 0
        assert_invariant(self.admin, user_id)
        return {r["kind"]: abs(r["delta_held"]) for r in rows if r["kind"] != "reserve"}

    def ledger_problems(self) -> tuple[int, int]:
        """(balances that drift from the ledger, stuck holds): what scripts/check_ledger.py
        counts, over the whole project."""
        audit = PgLedgerAuditRepo(OneConnection(self.admin))
        return len(audit.balance_drift()), len(audit.stuck_holds())

    def round_trip_ms(self) -> float:
        """The median of a few trivial queries from this machine."""
        times = []
        for _ in range(15):
            began = time.perf_counter()
            self.admin.execute("select 1").fetchone()
            times.append((time.perf_counter() - began) * 1000)
        return statistics.median(times)

    # ─── cleaning up ─────────────────────────────────────────────────────────────

    def clean(self) -> None:
        sessions, jobs = self._new("cv_sessions"), self._new("jobs")
        reservations = self._new("credit_reservations")
        run = self.admin.execute
        held = (
            "select id::text as id from public.credit_reservations "
            "where status = 'held' and id = any(%s::uuid[])"
        )
        for row in run(held, (reservations,)).fetchall():
            run("select public.credits_settle(%s, 0, %s)", (row["id"], f"settle:{row['id']}"))
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            run(f"delete from lg.{table} where thread_id = any(%s)", (sessions,))  # noqa: S608
        run("delete from public.jobs where id = any(%s::uuid[])", (jobs,))
        run("delete from public.cv_sessions where id = any(%s::uuid[])", (sessions,))
        run("delete from public.credit_reservations where id = any(%s::uuid[])", (reservations,))
        run(
            "delete from public.idempotency_keys "
            "where user_id = any(%s::uuid[]) and created_at >= %s",
            (self._live.users, self._since),
        )
        for user_id, session_id in self._stored(sessions):
            self._storage.delete_prefix(RENDERS_BUCKET, f"{user_id}/{session_id}")

    def _stored(self, sessions: list[str]) -> list[tuple[str, str]]:
        sql = (
            "select distinct split_part(name, '/', 1) as u, split_part(name, '/', 2) as s "
            "from storage.objects where bucket_id = %s and split_part(name, '/', 2) = any(%s)"
        )
        rows = self.admin.execute(sql, (RENDERS_BUCKET, sessions)).fetchall()
        return [(r["u"], r["s"]) for r in rows if r["u"] in self._live.users]

    def clean_profiles(self) -> None:
        sql = "delete from public.master_profiles where id = any(%s::uuid[])"
        self.admin.execute(sql, (self._new("master_profiles"),))
