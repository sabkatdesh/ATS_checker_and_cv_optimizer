"""public.payment_events (dedupe) and payment_intents. Credits move through credits_grant()."""

import uuid
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.credit_repo import GRANT_SQL
from app.adapters.db.errors import map_db_errors
from app.ports.payments import EventState, FulfilResult
from app.ports.repositories import JsonDict

# A webhook has no signed-in user, so these are keyed by event and intent, not by user.
_INSERT_EVENT = (
    "insert into public.payment_events (provider, event_id, payload) "
    "values (%(provider)s, %(event_id)s, %(payload)s) "
    "on conflict (event_id) do nothing returning id"
)
_SELECT_EVENT = (
    "select provider, processed_at from public.payment_events where event_id = %(event_id)s"
)
_MARK_PROCESSED = (
    "update public.payment_events set processed_at = now() "
    "where provider = %(provider)s and event_id = %(event_id)s and processed_at is null"
)
# The row lock holds until commit, so two events for one intent cannot both grant.
_LOCK_INTENT = (
    "select user_id::text as user_id, credits, status from public.payment_intents "
    "where id = %(intent_id)s and provider = %(provider)s for update"
)
_MARK_PAID = "update public.payment_intents set status = 'paid' where id = %(intent_id)s"
_HAS_PAID = "update public.profiles set never_paid = false where user_id = %(user_id)s"


def _is_uuid(value: str | None) -> bool:
    try:
        uuid.UUID(value or "")
    except ValueError:
        return False
    return True


class PgPaymentRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def record_event(self, provider: str, event_id: str, payload: JsonDict) -> EventState:
        params = {"provider": provider, "event_id": event_id, "payload": Jsonb(payload)}
        with map_db_errors(), self._pool.connection() as conn:
            if conn.execute(_INSERT_EVENT, params).fetchone() is not None:
                return "new"
            row = conn.execute(_SELECT_EVENT, {"event_id": event_id}).fetchone()
        if row is None:
            return "pending"
        if row["provider"] != provider:
            return "foreign"
        return "pending" if row["processed_at"] is None else "processed"

    def fulfil(self, intent_id: str | None, provider: str, idem: str) -> FulfilResult:
        if not _is_uuid(intent_id):
            return "unknown"
        intent = {"intent_id": intent_id, "provider": provider}
        with map_db_errors(), self._pool.connection() as conn, conn.transaction():
            row = conn.execute(_LOCK_INTENT, intent).fetchone()
            if row is None or row["user_id"] is None:  # null: the account was deleted
                return "unknown"
            if row["status"] != "created":
                return "not_payable"
            grant = {
                "user_id": row["user_id"],
                "amount": row["credits"],
                "kind": "purchase",
                "idem": idem,
            }
            with map_credit_errors():
                conn.execute(GRANT_SQL, grant)
            conn.execute(_MARK_PAID, intent)
            conn.execute(_HAS_PAID, {"user_id": row["user_id"]})
        return "granted"

    def mark_processed(self, provider: str, event_id: str) -> None:
        with map_db_errors(), self._pool.connection() as conn:
            conn.execute(_MARK_PROCESSED, {"provider": provider, "event_id": event_id})
