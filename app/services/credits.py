"""Pricing a generation and reserving its price."""

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config.credit_settings import LimitSettings
from app.domain.credits.day import DayWindow, day_window
from app.domain.credits.errors import DailyLimitReached, UnknownTemplate
from app.domain.credits.pricing import (
    DEFAULT_TIER,
    PriceQuote,
    PricingTable,
    quote,
    upgrade_charge,
)
from app.domain.jobs.errors import ConcurrencyLimited
from app.ports.credits import (
    CreditOpsRepo,
    GenerationStartRepo,
    JobLimits,
    NewJob,
    NewSession,
    StartContext,
    Started,
    TierUpgrade,
    TierUpgradeRepo,
)
from app.ports.repositories import (
    CreditReadRepo,
    JsonDict,
    MasterProfileRepo,
    ProfileRepo,
    TemplateRepo,
)

DEFAULT_TEMPLATE = "classic"


def choose_template(
    requested: str | None, profile: JsonDict | None, active_tier: Callable[[str], str | None]
) -> tuple[str, str]:
    """(id, tier) of the requested template, else the profile's preferred one, else classic.
    Only an explicit request is refused; a stale preference falls back."""
    if requested is not None:
        tier = active_tier(requested)
        if tier is None:
            raise UnknownTemplate(requested)
        return requested, tier
    preferred = (profile or {}).get("preferred_template")
    if isinstance(preferred, str) and preferred:
        tier = active_tier(preferred)
        if tier is not None:
            return preferred, tier
    tier = active_tier(DEFAULT_TEMPLATE)
    if tier is None:
        raise UnknownTemplate(DEFAULT_TEMPLATE)
    return DEFAULT_TEMPLATE, tier


class CreditsService:
    def __init__(
        self,
        *,
        pricing: PricingTable,
        limits: LimitSettings,
        templates: TemplateRepo,
        profiles: ProfileRepo,
        master_profiles: MasterProfileRepo,
        credits: CreditReadRepo,
        credit_ops: CreditOpsRepo,
        generation_start: GenerationStartRepo,
        tier_upgrades: TierUpgradeRepo,
        clock: Callable[[], datetime],
    ) -> None:
        self._pricing, self._limits, self._clock = pricing, limits, clock
        self._templates, self._profiles = templates, profiles
        self._master_profiles = master_profiles
        self._credits, self._credit_ops = credits, credit_ops
        self._generation_start = generation_start
        self._tier_upgrades = tier_upgrades

    def _active_tier(self, template_id: str) -> str | None:
        row = self._templates.get_active(template_id)
        return None if row is None else str(row["tier"])

    def priced_template(
        self, user_id: str, template_id: str | None, cover_letter: bool, deep_tailoring: bool
    ) -> tuple[str, PriceQuote]:
        """The template to use and its price; the tier comes from the database only."""
        profile = self._master_profiles.get_default(user_id) if template_id is None else None
        chosen, tier = choose_template(template_id, profile, self._active_tier)
        return chosen, self._quote(tier, cover_letter, deep_tailoring)

    def start_context(self, user_id: str) -> StartContext:
        return self._generation_start.context(user_id)

    def priced_in(
        self,
        context: StartContext,
        template_id: str | None,
        cover_letter: bool,
        deep_tailoring: bool = False,
    ) -> tuple[str, PriceQuote]:
        """priced_template() for a start, from what was already read."""
        chosen, tier = choose_template(template_id, context.profile, context.tiers.get)
        return chosen, self._quote(tier, cover_letter, deep_tailoring)

    def _quote(self, tier: str, cover_letter: bool, deep_tailoring: bool) -> PriceQuote:
        return quote(self._pricing, tier, cover_letter=cover_letter, deep_tailoring=deep_tailoring)

    def quote_for(
        self, user_id: str, template_id: str | None, cover_letter: bool, deep_tailoring: bool
    ) -> PriceQuote:
        return self.priced_template(user_id, template_id, cover_letter, deep_tailoring)[1]

    def start(
        self, new: NewSession, job: NewJob | None = None, *, never_paid: bool | None = None
    ) -> Started:
        """Create the session (and its queued job) and hold its price. `never_paid` as just read
        for this start; None reads it. Raises DailyLimitReached, ConcurrencyLimited or
        CreationRateLimited with retry_after."""
        window = self._today()
        if never_paid is None:
            never_paid = self._profiles.never_paid(new.user_id)
        cap = self._limits.never_paid_daily_generations if never_paid else None
        limits = None if job is None else self._job_limits(never_paid)
        try:
            return self._generation_start.start(
                new,
                new.price_credits,
                f"reserve:{new.session_id}",
                cap,
                window.start_utc,
                job=job,
                limits=limits,
            )
        except DailyLimitReached as exc:
            raise DailyLimitReached(exc.limit, window.seconds_left) from None
        except ConcurrencyLimited as exc:
            raise ConcurrencyLimited(exc.limit, self._limits.concurrency_retry_after_s) from None

    def _job_limits(self, never_paid: bool) -> JobLimits:
        limits = self._limits
        concurrency = limits.concurrency_never_paid if never_paid else limits.concurrency_paid
        return JobLimits(concurrency, limits.job_creations_per_hour)

    def upgrade(self, user_id: str, session_id: str, tier: str) -> TierUpgrade:
        """Charge what `tier` costs above the tier already paid for; never refunds."""

        def charge_for(paid: str | None) -> int:
            return upgrade_charge(self._pricing, paid or DEFAULT_TIER, tier)

        key = f"upgrade:{session_id}:{tier}"
        return self._tier_upgrades.upgrade(user_id, session_id, tier, charge_for, key)

    def _today(self) -> DayWindow:
        return day_window(self._clock(), ZoneInfo(self._limits.day_timezone))

    def _daily_cap(self, user_id: str) -> int | None:
        """Only accounts that have never paid are capped."""
        capped = self._profiles.never_paid(user_id)
        return self._limits.never_paid_daily_generations if capped else None

    def daily_remaining(self, user_id: str) -> int | None:
        """Starts left today; None when the account is not capped."""
        cap = self._daily_cap(user_id)
        if cap is None:
            return None
        used = self._generation_start.count_today(user_id, self._today().start_utc)
        return max(0, cap - used)

    def release(self, reservation_id: str) -> None:
        """Return the whole hold of a run that never started."""
        self._credit_ops.settle(reservation_id, 0, f"settle:{reservation_id}")

    def available(self, user_id: str) -> int:
        balance, held = self._credits.balance(user_id)
        return balance - held
