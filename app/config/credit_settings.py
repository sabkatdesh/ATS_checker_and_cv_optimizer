"""Pricing, limit and payment settings (env prefixes PRICING__, LIMITS__, PAYMENTS__)."""

from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, SecretStr, field_validator

_CONFIG_DIR = Path(__file__).resolve().parent


class PricingSettings(BaseModel):
    file: Path = _CONFIG_DIR / "pricing.yaml"


class LimitSettings(BaseModel):
    never_paid_daily_generations: int = 5
    day_timezone: str = "Asia/Dhaka"  # the daily cap resets at midnight here

    @field_validator("day_timezone")
    @classmethod
    def _check_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("must be an IANA time zone name, such as Asia/Dhaka") from None
        return v


class PaymentsSettings(BaseModel):
    buy_credits_live: bool = False
    provider: str = "null"
    webhook_secret: SecretStr | None = None

    @field_validator("webhook_secret")
    @classmethod
    def _blank_is_unset(cls, v: SecretStr | None) -> SecretStr | None:
        """An empty HMAC key would let anyone sign a webhook."""
        return v if v is not None and v.get_secret_value().strip() else None
