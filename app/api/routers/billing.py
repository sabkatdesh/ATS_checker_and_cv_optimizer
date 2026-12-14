"""Balance, ledger and price reads (credits change only in SQL functions)."""

import re
from datetime import datetime
from functools import partial

from fastapi import APIRouter, Depends, Header, Request

from app.api.credit_problems import credit_problems
from app.api.deps import get_container, require_user, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.api.ledger_cursor import decode_cursor, encode_cursor
from app.config.settings import ConfigError
from app.container import Container
from app.domain.credits.bonus import load_disposable_domains
from app.domain.credits.pricing import quote
from app.ports.auth import VerifiedUser
from app.ports.repositories import BonusUnavailable, JsonDict
from app.services.signup_bonus import BonusDeps, claim_signup_bonus

router = APIRouter()
MAX_PAGE_SIZE = 100
# History label when a ledger row carries no reason.
KIND_LABELS = {
    "signup_bonus": "Signup bonus",
    "reserve": "Credits reserved",
    "capture": "CV generation",
    "release": "Credits released",
    "tier_upgrade": "Tier upgrade",
    "purchase": "Credit purchase",
    "refund_admin": "Refund",
    "adjustment": "Adjustment",
}
DEFAULT_KIND_LABEL = "Credit change"


def _transaction(row: JsonDict) -> JsonDict:
    created = row.get("created_at")
    kind = row.get("kind")
    return {
        "id": row.get("id"),
        "amount": row.get("delta_balance"),
        "type": kind,
        "description": row.get("reason") or KIND_LABELS.get(str(kind), DEFAULT_KIND_LABEL),
        "created_at": created.isoformat() if isinstance(created, datetime) else created,
    }


@router.get("/billing/balance")
def get_balance(authorization: str = Header(None), c: Container = Depends(get_container)):
    """`balance` is what can be spent (total minus held)."""
    user_id = require_user_id(c, authorization)
    total, held = c.credits.balance(user_id)
    standard = quote(c.pricing, "standard", cover_letter=False, deep_tailoring=False)
    return {
        "balance": total - held,
        "held": held,
        "total": total,
        "cost_per_cv": standard.total,
        "buy_credits_live": c.settings.payments.buy_credits_live,
    }


@router.get("/billing/history")
def billing_history(authorization: str = Header(None), c: Container = Depends(get_container)):
    """Ledger rows, newest first."""
    user_id = require_user_id(c, authorization)
    return {"transactions": [_transaction(r) for r in c.credits.ledger(user_id)]}


@router.get("/billing/ledger")
def billing_ledger(
    cursor: str | None = None,
    limit: int = 20,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """Ledger rows, newest first, one page at a time."""
    user_id = require_user_id(c, authorization)
    before = None if cursor is None else decode_cursor(cursor)
    size = min(max(limit, 1), MAX_PAGE_SIZE)
    rows = c.credit_ops.ledger_page(user_id, before, size + 1)  # one extra: is there more?
    page = rows[:size]
    last = page[-1] if len(rows) > size else None
    return {
        "items": [
            _transaction(r) | {"held_change": r["delta_held"], "session_id": r["session_id"]}
            for r in page
        ],
        "next_cursor": encode_cursor(last["created_at"], last["id"]) if last else None,
    }


@router.get("/billing/price-quote")
def price_quote(
    template_id: str | None = None,
    cover_letter: bool = False,
    deep_tailoring: bool = False,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """What a start with these choices would reserve. Without a template_id the template is
    picked as /sessions/start picks it."""
    user_id = require_user_id(c, authorization)
    service = c.credits_service
    with credit_problems(partial(service.available, user_id)):
        price = service.quote_for(user_id, template_id, cover_letter, deep_tailoring)
    available = service.available(user_id)
    return {
        "price": price.total,
        "breakdown": {
            "tier": price.tier_price,
            "cover_letter": price.cover_letter,
            "deep_tailoring": price.deep_tailoring,
        },
        "tier": price.tier,
        "available": available,
        "sufficient": available >= price.total,
        "daily_remaining": service.daily_remaining(user_id),
    }


@router.post("/billing/checkout")
def checkout(authorization: str = Header(None), c: Container = Depends(get_container)):
    """No credit packs or prices are defined yet, so there is nothing to make a payment
    intent from: the route stays closed until a real provider brings them."""
    require_user_id(c, authorization)
    raise AppError(
        "PAYMENTS_NOT_AVAILABLE",
        503,
        "Payments not available",
        "Buying credits is not available yet.",
    )


_DEVICE_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def client_ip(request: Request, hops: int, header: str | None) -> str:
    """The configured edge header, else the Nth X-Forwarded-For entry from the right, else
    the socket peer. Entries further left than the trusted hops can be forged by the client."""
    peer = request.client.host if request.client else "unknown"
    if header:
        value = request.headers.get(header, "").split(",")[0].strip()
        if value:
            return value
    if hops > 0:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        parts = [p for p in parts if p]
        if len(parts) >= hops:
            return parts[-hops]
    return peer


def device_id(raw: str | None) -> str | None:
    return raw if raw and _DEVICE_ID.fullmatch(raw) else None


@router.post("/billing/claim-signup-bonus")
def claim_bonus(
    request: Request,
    authorization: str = Header(None),
    x_device_id: str | None = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """One-time signup bonus; repeat calls are no-ops that report the current state."""
    user = require_user(c, authorization)
    return run_idempotent(
        c,
        user.user_id,
        idempotency_key,
        "POST /billing/claim-signup-bonus",
        {},
        partial(_claim, c, user, request, x_device_id),
        required=False,
    )


def _claim(
    c: Container, user: VerifiedUser, request: Request, x_device_id: str | None
) -> tuple[int, JsonDict]:
    deps = BonusDeps(c.profiles, c.credits, c.guards, c.settings.bonus, load_disposable_domains())
    api = c.settings.api
    ip = client_ip(request, api.trusted_proxy_hops, api.client_ip_header)
    try:
        outcome, balance = claim_signup_bonus(user, ip, device_id(x_device_id), deps)
    except ConfigError:
        raise AppError(
            "BONUS_UNAVAILABLE", 503, "Service unavailable", "Please try again shortly."
        ) from None
    except BonusUnavailable:
        raise AppError(
            "BONUS_UNAVAILABLE",
            409,
            "Bonus unavailable",
            "The signup bonus is not available for this account.",
        ) from None
    if outcome == "email_not_verified":
        raise AppError(
            "EMAIL_NOT_VERIFIED", 403, "Email not verified", "Verify your email to claim credits."
        )
    return 200, {"status": outcome, "balance": balance}
