"""Ports for payments: the provider (checkout, webhook, refund) and the payment records."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from app.ports.repositories import JsonDict

PaymentEventKind = Literal["payment_succeeded", "payment_failed", "refunded"]
# new: just stored. pending: stored before but never processed. processed: a duplicate.
# foreign: the event id is already taken by another provider.
EventState = Literal["new", "pending", "processed", "foreign"]
# unknown: no such intent for this provider and a live account. not_payable: already settled.
FulfilResult = Literal["granted", "unknown", "not_payable"]


class PaymentsNotAvailable(Exception):
    """The active provider cannot take or return money."""


class WebhookRejected(Exception):
    """The webhook call is not authentic or not readable."""


@dataclass(frozen=True)
class PaymentIntent:
    """A payment_intents row. `credits` is what a successful payment grants."""

    id: str
    user_id: str | None
    provider: str
    amount_minor: int
    currency: str
    credits: int
    status: str = "created"
    provider_ref: str | None = None


@dataclass(frozen=True)
class CheckoutRedirect:
    url: str
    provider_ref: str | None = None


@dataclass(frozen=True)
class PaymentEvent:
    provider: str
    event_id: str
    kind: PaymentEventKind
    intent_id: str | None
    raw: JsonDict


class PaymentProvider(Protocol):
    name: str

    def create_checkout(self, intent: PaymentIntent) -> CheckoutRedirect: ...

    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> PaymentEvent:
        """Raises WebhookRejected unless the provider signed exactly this body."""
        ...

    def refund(self, provider_ref: str) -> None: ...


class PaymentRepo(Protocol):
    def record_event(self, provider: str, event_id: str, payload: JsonDict) -> EventState:
        """Store the event once per event_id and say where it stands."""
        ...

    def fulfil(self, intent_id: str | None, provider: str, idem: str) -> FulfilResult:
        """In one transaction, serialised per intent: grant the stored intent's credits
        with ledger key `idem`, mark the intent paid and the profile as having paid.
        Only an intent still in status 'created' is granted."""
        ...

    def mark_processed(self, provider: str, event_id: str) -> None: ...
