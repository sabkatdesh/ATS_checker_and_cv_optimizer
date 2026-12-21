from contextvars import ContextVar

from fastapi import HTTPException, Request

from app.api.errors import AppError
from app.config.settings import ConfigError
from app.container import Container
from app.ports.auth import AuthUnavailable, VerifiedUser
from app.ports.repositories import SessionRow

# (token, user) the rate limiter verified for the current request, so it is done once.
verified_user: ContextVar[tuple[str, VerifiedUser] | None] = ContextVar(
    "verified_user", default=None
)


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def bearer_token(authorization: str | None) -> str | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return authorization.replace("Bearer ", "")


def require_user(container: Container, authorization: str | None) -> VerifiedUser:
    token = bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    known = verified_user.get()
    if known is not None and known[0] == token:
        return known[1]
    try:
        return container.auth.verify(token)
    except (AuthUnavailable, ConfigError):
        raise AppError(
            "AUTH_UNAVAILABLE", 503, "Service unavailable", "Please try again shortly."
        ) from None
    except Exception:
        raise HTTPException(
            status_code=401, detail="Invalid or expired session. Please log in again."
        ) from None


def require_user_id(container: Container, authorization: str | None) -> str:
    return require_user(container, authorization).user_id


def require_session(container: Container, user_id: str, session_id: str) -> SessionRow:
    """404 for a missing row, another user's row and a malformed id alike (no 403 oracle)."""
    row = container.sessions.get(user_id, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return row
