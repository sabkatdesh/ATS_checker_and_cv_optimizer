"""In-memory PaymentRepo mirroring PgPaymentRepo on the memory credit and profile fakes."""

import uuid
from dataclasses import dataclass, replace
from typing import Any

from app.ports.payments import EventState, FulfilResult, PaymentIntent, PaymentRepo
from app.ports.repositories import JsonDict
from tests.fakes.memory_repos import MemoryCreditRepo, MemoryProfileRepo


@dataclass
class _Event:
    provider: str
    payload: JsonDict
    processed: bool = False


class MemoryPaymentRepo:
    def __init__(self, credits: MemoryCreditRepo, profiles: MemoryProfileRepo) -> None:
        self._credits = credits
        self._profiles = profiles
        self.events: dict[str, _Event] = {}
        self.intents: dict[str, PaymentIntent] = {}

    def add_intent(
        self, user_id: str | None, credits: int = 50, provider: str = "fake", **over: Any
    ) -> str:
        intent = PaymentIntent(str(uuid.uuid4()), user_id, provider, 50000, "BDT", credits)
        intent = replace(intent, **over)
        self.intents[intent.id] = intent
        return intent.id

    def record_event(self, provider: str, event_id: str, payload: JsonDict) -> EventState:
        old = self.events.get(event_id)
        if old is None:
            self.events[event_id] = _Event(provider, payload)
            return "new"
        if old.provider != provider:
            return "foreign"
        return "processed" if old.processed else "pending"

    def fulfil(self, intent_id: str | None, provider: str, idem: str) -> FulfilResult:
        intent = self.intents.get(intent_id or "")
        if intent is None or intent.provider != provider or intent.user_id is None:
            return "unknown"
        if intent.status != "created":
            return "not_payable"
        self._credits.grant(intent.user_id, intent.credits, "purchase", idem)
        self.intents[intent.id] = replace(intent, status="paid")
        self._profiles.paid.add(intent.user_id)
        return "granted"

    def mark_processed(self, provider: str, event_id: str) -> None:
        self.events[event_id].processed = True


_conforms: PaymentRepo = MemoryPaymentRepo(MemoryCreditRepo(), MemoryProfileRepo())
