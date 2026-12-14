"""PAYMENTS__PROVIDER to provider. A real integration is added here and reads its secret
from the settings it is given."""

from collections.abc import Callable

from app.adapters.payments.null_provider import NullPaymentProvider
from app.config.credit_settings import PaymentsSettings
from app.config.settings import ConfigError
from app.ports.payments import PaymentProvider

_PROVIDERS: dict[str, Callable[[PaymentsSettings], PaymentProvider]] = {
    "null": lambda settings: NullPaymentProvider(),
}


def provider_for(name: str, settings: PaymentsSettings) -> PaymentProvider:
    build = _PROVIDERS.get(name)
    if build is None:
        raise ConfigError(f"PAYMENTS__PROVIDER must be one of: {', '.join(_PROVIDERS)}")
    return build(settings)
