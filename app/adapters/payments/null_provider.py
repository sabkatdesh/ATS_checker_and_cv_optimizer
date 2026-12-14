"""The provider in place until a real one is integrated: it refuses everything."""

from collections.abc import Mapping

from app.ports.payments import (
    CheckoutRedirect,
    PaymentEvent,
    PaymentIntent,
    PaymentsNotAvailable,
    WebhookRejected,
)


class NullPaymentProvider:
    name = "null"

    def create_checkout(self, intent: PaymentIntent) -> CheckoutRedirect:
        raise PaymentsNotAvailable

    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> PaymentEvent:
        raise WebhookRejected

    def refund(self, provider_ref: str) -> None:
        raise PaymentsNotAvailable
