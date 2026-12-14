"""Credit wiring for Container: credit repositories, price list, idempotency store."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.adapters.db.credit_repo import PgCreditRepo
from app.adapters.db.generation_start_repo import PgGenerationStartRepo
from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from app.adapters.db.payment_repo import PgPaymentRepo
from app.adapters.db.tier_upgrade_repo import PgTierUpgradeRepo
from app.adapters.payments.registry import provider_for
from app.config.settings import AppSettings
from app.domain.credits.pricing import PricingTable
from app.ports.credits import (
    CreditOpsRepo,
    GenerationStartRepo,
    LedgerAuditRepo,
    TierUpgradeRepo,
)
from app.ports.idempotency import IdempotencyStore
from app.ports.payments import PaymentProvider, PaymentRepo
from app.ports.repositories import (
    CreditReadRepo,
    MasterProfileRepo,
    ProfileRepo,
    TemplateRepo,
)
from app.services.credits import CreditsService

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool


@dataclass(frozen=True)
class PaymentPorts:
    """Overrides for the payment provider and records; None means the configured default."""

    provider: PaymentProvider | None = None
    repo: PaymentRepo | None = None


class CreditsWiring:
    """Mixin: Container provides settings, the lock and the pool."""

    settings: AppSettings
    _lock: AbstractContextManager[Any]

    if TYPE_CHECKING:

        @property
        def pool(self) -> "ConnectionPool": ...

        @property
        def templates(self) -> TemplateRepo: ...

        @property
        def profiles(self) -> ProfileRepo: ...

        @property
        def master_profiles(self) -> MasterProfileRepo: ...

    def _init_credits(
        self,
        credits: CreditReadRepo | None,
        credit_ops: CreditOpsRepo | None,
        idempotency: IdempotencyStore | None,
        generation_start: GenerationStartRepo | None,
        tier_upgrades: TierUpgradeRepo | None,
        payments: PaymentPorts | None,
    ) -> None:
        ports = payments or PaymentPorts()
        config = self.settings.payments
        # Built now (no I/O), so an unknown PAYMENTS__PROVIDER fails at boot.
        self.payment_provider = ports.provider or provider_for(config.provider, config)
        self._payment_repo = ports.repo
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self._generation_start = generation_start
        self._tier_upgrades = tier_upgrades
        self._idempotency = idempotency
        self._credits = credits
        self._credit_ops = credit_ops
        self._pricing: PricingTable | None = None
        self._ledger_audit: LedgerAuditRepo | None = None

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
    def generation_start(self) -> GenerationStartRepo:
        with self._lock:
            if self._generation_start is None:
                self._generation_start = PgGenerationStartRepo(self.pool)
            return self._generation_start

    @property
    def tier_upgrades(self) -> TierUpgradeRepo:
        with self._lock:
            if self._tier_upgrades is None:
                self._tier_upgrades = PgTierUpgradeRepo(self.pool)
            return self._tier_upgrades

    @property
    def ledger_audit(self) -> LedgerAuditRepo:
        with self._lock:
            if self._ledger_audit is None:
                self._ledger_audit = PgLedgerAuditRepo(self.pool)
            return self._ledger_audit

    @property
    def payment_repo(self) -> PaymentRepo:
        with self._lock:
            if self._payment_repo is None:
                self._payment_repo = PgPaymentRepo(self.pool)
            return self._payment_repo

    @property
    def credits_service(self) -> CreditsService:
        """Stateless, so built per use from the shared repositories."""
        return CreditsService(
            pricing=self.pricing,
            limits=self.settings.limits,
            templates=self.templates,
            profiles=self.profiles,
            master_profiles=self.master_profiles,
            credits=self.credits,
            credit_ops=self.credit_ops,
            generation_start=self.generation_start,
            tier_upgrades=self.tier_upgrades,
            clock=self.clock,
        )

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
