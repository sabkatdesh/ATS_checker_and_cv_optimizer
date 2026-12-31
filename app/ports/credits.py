"""Ports for credit operations. Balances change only through the SQL functions."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.domain.terms import TERMS_VERSION
from app.ports.account import AccountRow
from app.ports.jobs import JobRow
from app.ports.repositories import JsonDict


@dataclass(frozen=True)
class ReservationRow:
    id: str
    amount: int
    captured: int
    status: str


@dataclass(frozen=True)
class NewSession:
    """The cv_sessions row a priced start inserts."""

    user_id: str
    session_id: str
    jd_text: str
    source_cv: JsonDict
    options: JsonDict
    template_id: str
    paid_tier: str
    price_credits: int


@dataclass(frozen=True)
class NewJob:
    """The generate job a priced start inserts with its session; `now` stamps it."""

    job_id: str
    idempotency_key: str
    now: datetime


@dataclass(frozen=True)
class JobLimits:
    """Checked under the user lock: active generate jobs, and jobs created in the last hour."""

    concurrency_cap: int
    creations_per_hour: int


@dataclass(frozen=True)
class StartContext:
    """What a start is checked and priced with, read together."""

    profile: JsonDict | None  # as MasterProfileRepo.get_default
    never_paid: bool  # as ProfileRepo.never_paid
    tiers: dict[str, str]  # tier by id of every active template
    account: AccountRow = AccountRow(TERMS_VERSION)  # as AccountRepo.get


@dataclass(frozen=True)
class Started:
    """A stored start: its hold, and the credits left to spend right after it."""

    reservation_id: str
    available: int


@dataclass(frozen=True)
class TierUpgrade:
    """The session's paid tier after an upgrade request, and what that request charged."""

    paid_tier: str | None
    charged: int


@dataclass(frozen=True)
class Drift:
    """A user whose balance row, ledger sums and open reservations disagree."""

    user_id: str
    balance: int
    ledger_balance: int
    held: int
    ledger_held: int


@dataclass(frozen=True)
class StuckHold:
    """A held reservation nothing will settle; both session fields are None if it was deleted."""

    reservation_id: str
    session_id: str | None
    status: str | None


class LedgerAuditRepo(Protocol):
    """Read-only checks across all users."""

    def balance_drift(self) -> list[Drift]:
        """Users where sum(delta_balance) is not the balance, sum(delta_held) or the open
        reservations are not held, or ledger rows or holds have no balance row."""
        ...

    def stuck_holds(self, older_than_s: int = 300) -> list[StuckHold]:
        """Holds of sessions finished (or gone) more than `older_than_s` ago, or of runs
        silent for over an hour. A paused (awaiting_input) session keeps its hold."""
        ...


class TierUpgradeRepo(Protocol):
    def upgrade(
        self,
        user_id: str,
        session_id: str,
        to_tier: str,
        charge_for: Callable[[str | None], int],
        idem: str,
    ) -> TierUpgrade:
        """In one transaction, serialised per session: read paid_tier, charge
        charge_for(paid_tier) with CreditOpsRepo.tier_upgrade and, when that is above 0, raise
        paid_tier to `to_tier`. Raises its errors; then nothing is charged or changed."""
        ...


class GenerationStartRepo(Protocol):
    def context(self, user_id: str) -> StartContext:
        """One read; writes and locks nothing."""
        ...

    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
        job: NewJob | None = None,
        limits: JobLimits | None = None,
    ) -> Started:
        """Insert the session and reserve `amount` in one transaction. With a `daily_cap`,
        concurrent starts of one user are serialised and count_today() must be below it.
        Raises DailyLimitReached (retry_after_s is 0: the caller owns the clock and the time
        zone) or the errors of CreditOpsRepo.reserve; either way nothing is stored.

        With a `job` (and its `limits`) the user is always locked, the session starts
        `queued`, and the same transaction checks the concurrency cap (ConcurrencyLimited,
        retry_after_s 0) and the hourly creation limit (CreationRateLimited, retry_after_s =
        oldest + 1h - job.now), then inserts the queued generate job holding the reservation.
        The job is stored as enqueued at job.now with FIRST_SEQ, the seq its delivery carries."""
        ...

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        """The user's sessions created since `day_start_utc`; failed ones do not count."""
        ...


class LetterStartRepo(Protocol):
    def start(self, job: JobRow, amount: int, per_hour: int) -> Started:
        """In one transaction under the user's lock: the hourly limit, a hold of `amount` and
        the letter job. Raises CreationRateLimited, LetterInProgress and the credit errors;
        then nothing is written."""
        ...


class CreditOpsRepo(Protocol):
    """Rejections raise app.domain.credits.errors: InsufficientCredits, AlreadySettled or
    CreditsRejected."""

    def reserve(self, user_id: str, session_id: str, amount: int, idem: str) -> str:
        """Hold `amount`; returns the reservation id. A replayed key returns the same id."""
        ...

    def settle(self, reservation_id: str, capture: int, idem: str) -> None:
        """Keep `capture` and release the rest. A replay with the same key is a no-op."""
        ...

    def tier_upgrade(
        self, user_id: str, session_id: str, from_tier: str, to_tier: str, amount: int, idem: str
    ) -> int:
        """Charge the difference once per key; returns the balance."""
        ...

    def open_reservation(self, user_id: str, session_id: str) -> ReservationRow | None:
        """The newest reservation of this user's session, whatever its status."""
        ...

    def reservation(self, user_id: str, reservation_id: str) -> ReservationRow | None:
        """This user's reservation by id, whatever its status."""
        ...

    def ledger_page(
        self, user_id: str, before: tuple[datetime, int] | None, limit: int
    ) -> list[JsonDict]:
        """Newest first by (created_at, id); only rows strictly older than `before`."""
        ...
