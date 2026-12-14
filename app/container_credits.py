"""Credit wiring for Container: credit repositories, price list, idempotency store."""

from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.adapters.db.credit_repo import PgCreditRepo
from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.config.settings import AppSettings
from app.domain.credits.pricing import PricingTable
from app.ports.credits import CreditOpsRepo
from app.ports.idempotency import IdempotencyStore
from app.ports.repositories import CreditReadRepo

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool


class CreditsWiring:
    """Mixin: Container provides settings, the lock and the pool."""

    settings: AppSettings
    _lock: AbstractContextManager[Any]

    if TYPE_CHECKING:

        @property
        def pool(self) -> "ConnectionPool": ...

    def _init_credits(
        self,
        credits: CreditReadRepo | None,
        credit_ops: CreditOpsRepo | None,
        idempotency: IdempotencyStore | None,
    ) -> None:
        self._idempotency = idempotency
        self._credits = credits
        self._credit_ops = credit_ops
        self._pricing: PricingTable | None = None

    @property
    def credits(self) -> CreditReadRepo:
        with self._lock:
            if self._credits is None:
                self._credits = PgCreditRepo(self.pool)
            return self._credits

    @property
    def credit_ops(self) -> CreditOpsRepo:
        with self._lock:
            if self._credit_ops is None:
                self._credit_ops = PgCreditOpsRepo(self.pool)
            return self._credit_ops

    @property
    def idempotency(self) -> IdempotencyStore:
        with self._lock:
            if self._idempotency is None:
                self._idempotency = PgIdempotencyStore(self.pool)
            return self._idempotency

    @property
    def pricing(self) -> PricingTable:
        with self._lock:
            if self._pricing is None:
                self._pricing = PricingTable.from_file(self.settings.pricing.file)
            return self._pricing

    def validate_pricing_config(self) -> PricingTable:
        """Load the price list; raises ConfigError. Needs no credentials or network."""
        return self.pricing
