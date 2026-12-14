"""One provider callback: verify, store once, grant from the stored intent, mark processed.

An event counts as a duplicate only once processed, so a redelivery after a failure runs
again; the grant cannot happen twice (PaymentRepo.fulfil). Logs carry ids only."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import structlog

from app.ports.payments import PaymentEvent, PaymentProvider, PaymentRepo

WebhookResult = Literal["processed", "duplicate", "ignored"]

_log = structlog.get_logger("payments")


@dataclass(frozen=True)
class WebhookDeps:
    provider: PaymentProvider
    payments: PaymentRepo


def handle_webhook(
    provider: str, headers: Mapping[str, str], body: bytes, deps: WebhookDeps
) -> WebhookResult:
    """Raises WebhookRejected before anything is stored."""
    event = deps.provider.verify_webhook(headers, body)
    state = deps.payments.record_event(provider, event.event_id, event.raw)
    if state == "processed":
        return "duplicate"
    if state == "foreign":
        _log.error("payments.event_id_collision", provider=provider, event_id=event.event_id)
        return "ignored"
    result = _apply(provider, event, deps.payments)
    deps.payments.mark_processed(provider, event.event_id)
    return result


def _apply(provider: str, event: PaymentEvent, payments: PaymentRepo) -> WebhookResult:
    ids = {"provider": provider, "event_id": event.event_id}
    if event.kind == "payment_failed":
        return "processed"
    if event.kind == "refunded":  # credits are not taken back automatically
        _log.warning("payments.refund_not_applied", **ids)
        return "ignored"
    outcome = payments.fulfil(event.intent_id, provider, f"purchase:{provider}:{event.event_id}")
    if outcome == "granted":
        _log.info("payments.granted", **ids)
        return "processed"
    # Money may have moved without credits: someone has to reconcile this.
    _log.warning("payments.not_granted", reason=outcome, **ids)
    return "ignored"
