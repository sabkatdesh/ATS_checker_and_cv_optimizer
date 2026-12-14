"""Credit prices from pricing.yaml: quotes for a generation and template upgrade charges."""

from dataclasses import dataclass
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config.settings import ConfigError
from app.domain.credits.errors import UnknownTier
from app.domain.credits.refund_policy import RefundRules

_STRICT_SHAPE = ConfigDict(frozen=True, extra="forbid")
# What a session with no recorded tier is taken to have paid for.
DEFAULT_TIER = "standard"


class OptionPrices(BaseModel):
    model_config = _STRICT_SHAPE

    cover_letter: int = Field(ge=0)
    deep_tailoring: int = Field(ge=0)


class ProfileImportPrice(BaseModel):
    model_config = _STRICT_SHAPE

    price: int = Field(ge=0)
    first_free: bool


class PricingTable(BaseModel):
    model_config = _STRICT_SHAPE

    version: int
    tiers: dict[str, int] = Field(min_length=1)  # file order = rank, cheapest first
    options: OptionPrices
    max_price: int
    profile_import: ProfileImportPrice
    refunds: RefundRules

    @model_validator(mode="after")
    def _check_prices(self) -> Self:
        prices = list(self.tiers.values())
        if prices[0] <= 0 or any(
            low >= high for low, high in zip(prices, prices[1:], strict=False)
        ):
            raise ValueError("tier prices must be positive and strictly increasing")
        if self.max_price < prices[-1]:
            raise ValueError("max_price must not be below the highest tier")
        return self

    @classmethod
    def from_file(cls, path: Path) -> Self:
        try:
            return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, yaml.YAMLError):  # ValueError: bad UTF-8 or invalid table
            raise ConfigError(f"Invalid pricing file {path.name}") from None


@dataclass(frozen=True)
class PriceQuote:
    total: int
    tier: str
    tier_price: int
    cover_letter: int
    deep_tailoring: int


def _tier_price(table: PricingTable, tier: str) -> int:
    try:
        return table.tiers[tier]
    except KeyError:
        raise UnknownTier(tier) from None


def quote(
    table: PricingTable, tier: str, *, cover_letter: bool, deep_tailoring: bool
) -> PriceQuote:
    """The total is capped at max_price; the parts stay uncapped."""
    tier_price = _tier_price(table, tier)
    letter = table.options.cover_letter if cover_letter else 0
    deep = table.options.deep_tailoring if deep_tailoring else 0
    total = min(tier_price + letter + deep, table.max_price)
    return PriceQuote(total, tier, tier_price, letter, deep)


def tier_rank(table: PricingTable, tier: str) -> int:
    _tier_price(table, tier)
    return list(table.tiers).index(tier)


def upgrade_charge(table: PricingTable, paid_tier: str, new_tier: str) -> int:
    """The tier difference; moving to a cheaper or equal tier is free (no refund)."""
    paid = _tier_price(table, paid_tier)
    return max(0, _tier_price(table, new_tier) - paid)
