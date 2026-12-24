"""In-memory CreditOpsRepo mirroring the SQL functions, on MemoryCreditRepo's balance/ledger."""

import uuid
from dataclasses import dataclass, replace
from datetime import datetime

from app.domain.credits.errors import AlreadySettled, CreditsRejected, InsufficientCredits
from app.ports.credits import ReservationRow
from app.ports.repositories import JsonDict
from tests.fakes.memory_repos import MemoryCreditRepo

_PAGE_COLUMNS = (
    "id", "kind", "delta_balance", "delta_held", "reason", "session_id", "created_at"
)  # fmt: skip


@dataclass(frozen=True)
class _Reservation:
    user_id: str
    session_id: str
    row: ReservationRow


def _check_key(idem: str) -> None:
    if not idem or not idem.strip():
        raise CreditsRejected("INVALID_IDEMPOTENCY_KEY")


class MemoryCreditOps:
    """Every check runs before the first write, so a rejection leaves no trace (rollback)."""

    def __init__(self, credits: MemoryCreditRepo) -> None:
        self._credits = credits
        self.reservations: dict[str, _Reservation] = {}

    def balance_of(self, user_id: str) -> tuple[int, int]:
        return self._credits.balance(user_id)

    def _replayed(self, user_id: str, kind: str, idem: str) -> JsonDict | None:
        old = self._credits.by_key.get(idem)
        if old is not None and (old["user_id"], old["kind"]) != (user_id, kind):
            raise CreditsRejected("IDEMPOTENCY_MISMATCH")
        return old

    def _require_available(self, user_id: str, amount: int) -> None:
        balance, held = self._credits.balance(user_id)
        if balance - held < amount:
            raise InsufficientCredits(amount)

    def _move(self, user_id: str, balance_delta: int, held_delta: int) -> None:
        balance, held = self._credits.balance(user_id)
        self._credits.balances[user_id] = (balance + balance_delta, held + held_delta)

    def reserve(self, user_id: str, session_id: str, amount: int, idem: str) -> str:
        _check_key(idem)
        if amount <= 0:
            raise CreditsRejected("INVALID_AMOUNT")
        with self._credits.lock:
            old = self._replayed(user_id, "reserve", idem)
            if old is not None:
                return str(old["reservation_id"])
            self._require_available(user_id, amount)
            res = str(uuid.uuid4())
            self._credits.append(
                user_id,
                "reserve",
                idem,
                delta_held=amount,
                reservation_id=res,
                session_id=session_id,
            )
            row = ReservationRow(res, amount, 0, "held")
            self.reservations[res] = _Reservation(user_id, session_id, row)
            self._move(user_id, 0, amount)
            return res

    def settle(self, reservation_id: str, capture: int, idem: str) -> None:
        _check_key(idem)
        if reservation_id is None:
            raise CreditsRejected("INVALID_RESERVATION")
        if capture < 0:
            raise CreditsRejected("INVALID_AMOUNT")
        with self._credits.lock:
            found = self.reservations.get(reservation_id)
            if found is None:
                raise CreditsRejected("RESERVATION_NOT_FOUND")
            keys = (f"{idem}:capture", f"{idem}:release")
            if found.row.status != "held":
                used = (self._credits.by_key.get(k) for k in keys)
                if any(r and r.get("reservation_id") == reservation_id for r in used):
                    return
                raise AlreadySettled
            amount = found.row.amount
            if capture > amount:
                raise CreditsRejected("INVALID_AMOUNT")
            entries = [
                (kind, key, delta_balance, delta_held)
                for kind, key, delta_balance, delta_held in (
                    ("capture", keys[0], -capture, -capture),
                    ("release", keys[1], 0, capture - amount),
                )
                if delta_held
            ]
            if any(key in self._credits.by_key for _, key, _, _ in entries):
                raise AlreadySettled  # the SQL function's unique violation
            for kind, key, delta_balance, delta_held in entries:
                self._credits.append(
                    found.user_id,
                    kind,
                    key,
                    delta_balance=delta_balance,
                    delta_held=delta_held,
                    reservation_id=reservation_id,
                    session_id=found.session_id,
                )
            self._move(found.user_id, -capture, -amount)
            status = "captured" if capture == amount else "released" if not capture else "partial"
            row = replace(found.row, captured=capture, status=status)
            self.reservations[reservation_id] = replace(found, row=row)

    def tier_upgrade(
        self, user_id: str, session_id: str, from_tier: str, to_tier: str, amount: int, idem: str
    ) -> int:
        _check_key(idem)
        if from_tier is None or to_tier is None:
            raise CreditsRejected("INVALID_TIER")
        if amount <= 0:
            raise CreditsRejected("INVALID_AMOUNT")
        with self._credits.lock:
            if self._replayed(user_id, "tier_upgrade", idem) is None:
                self._require_available(user_id, amount)
                self._credits.append(
                    user_id,
                    "tier_upgrade",
                    idem,
                    delta_balance=-amount,
                    session_id=session_id,
                    reason=f"{from_tier}->{to_tier}",
                )
                self._move(user_id, -amount, 0)
            return self._credits.balance(user_id)[0]

    def open_reservation(self, user_id: str, session_id: str) -> ReservationRow | None:
        for found in reversed(list(self.reservations.values())):  # insertion order = age
            if (found.user_id, found.session_id) == (user_id, session_id):
                return found.row
        return None

    def reservation(self, user_id: str, reservation_id: str) -> ReservationRow | None:
        found = self.reservations.get(reservation_id)
        return found.row if found is not None and found.user_id == user_id else None

    def ledger_page(
        self, user_id: str, before: tuple[datetime, int] | None, limit: int
    ) -> list[JsonDict]:
        mine = [
            r
            for r in self._credits.ledger_rows
            if r["user_id"] == user_id and (before is None or (r["created_at"], r["id"]) < before)
        ]
        mine.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return [{c: r[c] for c in _PAGE_COLUMNS} for r in mine[:limit]]
