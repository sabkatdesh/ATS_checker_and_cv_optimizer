"""Test-only PaymentProvider: HMAC-SHA256 of the raw body in X-Fake-Signature."""

import hashlib
import hmac
import json
from collections.abc import Mapping
from typing import get_args

from app.ports.payments import (
    CheckoutRedirect,
    PaymentEvent,
    PaymentEventKind,
    PaymentIntent,
    PaymentProvider,
    WebhookRejected,
)

SIGNATURE_HEADER = "x-fake-signature"
SECRET = "test-webhook-secret"


def sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class FakePaymentProvider:
    name = "fake"

    def __init__(self, secret: str | None = SECRET) -> None:
        self._secret = secret

    def create_checkout(self, intent: PaymentIntent) -> CheckoutRedirect:
        return CheckoutRedirect(url=f"https://pay.example.test/{intent.id}", provider_ref="ref-1")

    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> PaymentEvent:
        if not self._secret:  # an empty HMAC key would let anyone sign
            raise WebhookRejected
        sent = {k.lower(): v for k, v in headers.items()}.get(SIGNATURE_HEADER, "")
        if not hmac.compare_digest(sent.encode(), sign(body, self._secret).encode()):
            raise WebhookRejected
        try:
            data = json.loads(body)
            event_id, kind = data["event_id"], data["kind"]
            intent_id = data.get("intent_id")
        except (ValueError, TypeError, KeyError, AttributeError):
            raise WebhookRejected from None
        if not isinstance(event_id, str) or not event_id or kind not in get_args(PaymentEventKind):
            raise WebhookRejected
        if not isinstance(intent_id, str | None):
            raise WebhookRejected
        return PaymentEvent(self.name, event_id, kind, intent_id, data)

    def refund(self, provider_ref: str) -> None:
        return None


_conforms: PaymentProvider = FakePaymentProvider()
