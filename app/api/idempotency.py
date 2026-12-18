"""Per-route Idempotency-Key helper. Only 2xx responses are stored; anything else frees the key."""

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable

import structlog
from fastapi.responses import JSONResponse

from app.api.errors import AppError
from app.container import Container
from app.ports.idempotency import InProgress, Mismatch, Replay
from app.ports.repositories import JsonDict

_KEY = re.compile(r"[A-Za-z0-9-]{8,64}")
_log = structlog.get_logger("idempotency")


def _request_hash(route: str, payload: JsonDict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{route}\n{canonical}".encode()).hexdigest()


def _release(c: Container, user_id: str, key: str) -> None:
    """Best effort: a failed release must not replace the response or error being returned."""
    try:
        c.idempotency.release(user_id, key)
    except Exception as exc:
        _log.error("idempotency.release_failed", error_type=type(exc).__name__)


def _require_key(required: bool) -> None:
    if required:
        raise AppError(
            "IDEMPOTENCY_KEY_REQUIRED",
            400,
            "Idempotency-Key required",
            "Send an Idempotency-Key header with this request.",
        )


def _begin(
    c: Container, user_id: str, key: str, route: str, payload: JsonDict
) -> JSONResponse | None:
    """Claim the key. A response is the stored replay; None means run the handler."""
    if not _KEY.fullmatch(key):
        raise AppError(
            "IDEMPOTENCY_KEY_INVALID",
            400,
            "Invalid Idempotency-Key",
            "Use 8 to 64 letters, digits or hyphens.",
        )
    begun = c.idempotency.begin(user_id, key, route, _request_hash(route, payload))
    if isinstance(begun, Replay):
        return JSONResponse(begun.body, status_code=begun.status_code)
    if isinstance(begun, Mismatch):
        raise AppError(
            "IDEMPOTENCY_MISMATCH",
            422,
            "Idempotency-Key reused",
            "This key was already used for a different request.",
        )
    if isinstance(begun, InProgress):
        raise AppError(
            "IDEMPOTENCY_IN_PROGRESS",
            409,
            "Request in progress",
            "The first request with this key is still running.",
            retry_after=1,
        )
    return None


def _finish(c: Container, user_id: str, key: str, status: int, body: JsonDict) -> None:
    if not 200 <= status < 300:
        _release(c, user_id, key)
        return
    try:
        c.idempotency.complete(user_id, key, status, body)
    except Exception as exc:
        # The work is done: keep the key held, so a retry cannot run it a second time.
        _log.error("idempotency.complete_failed", error_type=type(exc).__name__)


def run_idempotent(
    c: Container,
    user_id: str,
    key: str | None,
    route: str,
    payload: JsonDict,
    handler: Callable[[], tuple[int, JsonDict]],
    *,
    required: bool,
) -> JSONResponse:
    """Run handler once per (user, key). payload must include the path params."""
    if key is None:
        _require_key(required)
        status, body = handler()
        return JSONResponse(body, status_code=status)
    replay = _begin(c, user_id, key, route, payload)
    if replay is not None:
        return replay
    try:
        status, body = handler()
        # Rendered before storing: a body that cannot be sent is never kept.
        response = JSONResponse(body, status_code=status)
    except BaseException:
        _release(c, user_id, key)
        raise
    _finish(c, user_id, key, status, body)
    return response


async def run_idempotent_async(
    c: Container,
    user_id: str,
    key: str | None,
    route: str,
    payload: JsonDict,
    handler: Callable[[], Awaitable[tuple[int, JsonDict]]],
    *,
    required: bool,
) -> JSONResponse:
    """run_idempotent for an async handler; the store is called off the event loop."""
    if key is None:
        _require_key(required)
        status, body = await handler()
        return JSONResponse(body, status_code=status)
    replay = await asyncio.to_thread(_begin, c, user_id, key, route, payload)
    if replay is not None:
        return replay
    try:
        status, body = await handler()
        response = JSONResponse(body, status_code=status)
    except BaseException:
        _release(c, user_id, key)  # inline: a cancelled request must still free its key
        raise
    await asyncio.to_thread(_finish, c, user_id, key, status, body)
    return response
