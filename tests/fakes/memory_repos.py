"""In-memory repositories mirroring the Pg adapters' behaviour."""

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime

from app.ports.repositories import BonusState, JsonDict


class MemoryProfileRepo:
    def __init__(self) -> None:
        self.prefs: dict[str, JsonDict] = {}
        self.bonus: dict[str, dict[str, datetime | None]] = {}
        self.paid: set[str] = set()

    def never_paid(self, user_id: str) -> bool:
        return user_id not in self.paid

    def get_preferences(self, user_id: str) -> JsonDict:
        return dict(self.prefs.get(user_id, {}))

    def save_preferences(self, user_id: str, prefs: JsonDict) -> None:
        self.prefs[user_id] = {**self.prefs.get(user_id, {}), **prefs}

    def bonus_state(self, user_id: str) -> BonusState:
        b = self.bonus.get(user_id, {})
        return BonusState(b.get("verified"), b.get("granted"), b.get("review"))

    def mark_bonus(self, user_id: str, *, granted: bool) -> None:
        b = self.bonus.setdefault(user_id, {})
        key = "granted" if granted else "review"
        b[key] = b.get(key) or datetime.now(UTC)


class MemoryMasterProfileRepo:
    def __init__(self) -> None:
        self.default: dict[str, JsonDict] = {}

    def get_default(self, user_id: str) -> JsonDict | None:
        if user_id not in self.default:
            return None
        return {**self.default[user_id], "user_id": user_id}

    def upsert_default(self, user_id: str, data: JsonDict) -> None:
        clean = {k: v for k, v in data.items() if k != "user_id"}
        self.default[user_id] = {**self.default.get(user_id, {}), **clean}


class MemoryPhotoRepo:
    def __init__(self) -> None:
        self.rows: dict[str, JsonDict] = {}  # user_id -> the current photo row

    def current(self, user_id: str) -> JsonDict | None:
        return dict(self.rows[user_id]) if user_id in self.rows else None

    def replace(self, user_id: str, photo: JsonDict) -> JsonDict | None:
        previous = self.rows.get(user_id)
        self.rows[user_id] = dict(photo)
        return dict(previous) if previous else None

    def clear(self, user_id: str) -> JsonDict | None:
        previous = self.rows.pop(user_id, None)
        return dict(previous) if previous else None


class MemoryTemplateRepo:
    def __init__(self) -> None:
        self.rows: list[JsonDict] = []

    def list_active(self) -> list[JsonDict]:
        return [r for r in self.rows if r.get("is_active", True)]

    def get_active(self, template_id: str) -> JsonDict | None:
        return next((dict(r) for r in self.list_active() if r["id"] == template_id), None)


_GRANT_KINDS = ("signup_bonus", "purchase", "adjustment", "refund_admin")


class MemoryCreditRepo:
    """Models credits_grant(): one ledger row per idempotency key; replays return the balance."""

    def __init__(self) -> None:
        self.balances: dict[str, tuple[int, int]] = {}
        self.ledger_rows: list[JsonDict] = []
        self.by_key: dict[str, JsonDict] = {}
        # The SQL functions serialise on key and balance row; MemoryCreditOps shares this lock.
        self.lock = threading.Lock()

    def balance(self, user_id: str) -> tuple[int, int]:
        return self.balances.get(user_id, (0, 0))

    def ledger(self, user_id: str, limit: int = 50) -> list[JsonDict]:
        mine = [dict(r) for r in self.ledger_rows if r["user_id"] == user_id]
        mine.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return mine[:limit]

    def grant(self, user_id: str, amount: int, kind: str, idem: str) -> int:
        with self.lock:
            return self._grant(user_id, amount, kind, idem)

    def _grant(self, user_id: str, amount: int, kind: str, idem: str) -> int:
        if not idem or not idem.strip():
            raise ValueError("credits_grant rejected: INVALID_IDEMPOTENCY_KEY")
        if amount is None or amount <= 0:
            raise ValueError("credits_grant rejected: INVALID_AMOUNT")
        if kind not in _GRANT_KINDS:
            raise ValueError("credits_grant rejected: INVALID_KIND")
        old = self.by_key.get(idem)
        if old is not None:
            if (old["user_id"], old["kind"]) != (user_id, kind):
                raise ValueError("credits_grant rejected: IDEMPOTENCY_MISMATCH")
            return self.balance(user_id)[0]
        self.append(user_id, kind, idem, delta_balance=amount)
        balance, held = self.balance(user_id)
        self.balances[user_id] = (balance + amount, held)
        return balance + amount

    def append(
        self,
        user_id: str,
        kind: str,
        idem: str,
        *,
        delta_balance: int = 0,
        delta_held: int = 0,
        reservation_id: str | None = None,
        session_id: str | None = None,
        reason: str | None = None,
    ) -> None:
        """Add one ledger row; the caller holds the lock and has checked the key."""
        row: JsonDict = {
            "id": len(self.ledger_rows) + 1,
            "user_id": user_id,
            "kind": kind,
            "delta_balance": delta_balance,
            "delta_held": delta_held,
            "reason": reason,
            "reservation_id": reservation_id,
            "session_id": session_id,
            "idempotency_key": idem,
            "created_at": datetime.now(UTC),
        }
        self.ledger_rows.append(row)
        self.by_key[idem] = row


LIFETIME_DAY = date(1970, 1, 1)


class MemoryGuardRepo:
    """Models claim_signup_bonus(): one lock, day-aware ip counter, lifetime device counter."""

    def __init__(
        self,
        profiles: MemoryProfileRepo,
        credits: MemoryCreditRepo,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.counts: dict[tuple[str, date], int] = {}
        self.granted_per_day: dict[date, int] = {}
        self._profiles, self._credits, self._today = profiles, credits, today
        self._lock = threading.Lock()

    def claim(
        self,
        user_id: str,
        ip_bucket: str,
        device_bucket: str | None,
        *,
        ip_max: int,
        device_max: int,
        amount: int,
        daily_max: int = 50,
    ) -> str:
        with self._lock:
            state = self._profiles.bonus_state(user_id)
            if state.granted_at is not None:
                return "already_granted"
            if state.verified_at is None:
                return "email_not_verified"
            if state.review_at is not None:
                return "pending_review"
            ip_key = (ip_bucket, self._today())
            dev_key = (device_bucket, LIFETIME_DAY) if device_bucket else None
            self.counts.setdefault(ip_key, 0)
            if dev_key:
                self.counts.setdefault(dev_key, 0)
            total = self.granted_per_day.get(self._today(), 0)
            if (
                total >= daily_max
                or self.counts[ip_key] >= ip_max
                or (dev_key and self.counts[dev_key] >= device_max)
            ):
                self._profiles.mark_bonus(user_id, granted=False)
                return "pending_review"
            self._credits.grant(user_id, amount, "signup_bonus", f"signup_bonus:{user_id}")
            self._profiles.mark_bonus(user_id, granted=True)
            self.granted_per_day[self._today()] = total + 1
            for key in (ip_key, dev_key):
                if key:
                    self.counts[key] += 1
            return "granted"
