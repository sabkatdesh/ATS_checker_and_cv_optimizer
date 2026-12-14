"""Provider callbacks. No login: the provider's signature is the only authority."""

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_container
from app.api.errors import AppError
from app.container import Container
from app.ports.payments import WebhookRejected
from app.services.payment_webhook import WebhookDeps, handle_webhook

router = APIRouter()
# Anyone can call this route; provider notifications are a few KiB.
MAX_WEBHOOK_BYTES = 64 * 1024


def _too_large() -> AppError:
    return AppError("PAYLOAD_TOO_LARGE", 413, "Payload too large", "The request body is too large.")


async def webhook_body(
    provider: str, request: Request, c: Container = Depends(get_container)
) -> bytes:
    """404 unless payments are live and this is the active provider, checked before the body
    is read; then the body, never buffering more than the limit."""
    if not c.settings.payments.buy_credits_live or provider != c.payment_provider.name:
        raise HTTPException(status_code=404, detail="Not Found")
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > MAX_WEBHOOK_BYTES:
        raise _too_large()
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WEBHOOK_BYTES:
            raise _too_large()
    return bytes(body)


@router.post("/payments/{provider}/webhook")
def payment_webhook(
    provider: str,
    request: Request,
    body: bytes = Depends(webhook_body),
    c: Container = Depends(get_container),
):
    deps = WebhookDeps(c.payment_provider, c.payment_repo)
    try:
        result = handle_webhook(provider, request.headers, body, deps)
    except WebhookRejected:
        raise AppError(
            "WEBHOOK_REJECTED", 400, "Webhook rejected", "The request could not be verified."
        ) from None
    return {"status": result}
