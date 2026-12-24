"""Re-rendering a finished CV in another template, charging only the tier difference."""

from dataclasses import dataclass

import structlog

from app.adapters.db.errors import DbConflict, DbUnavailable
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.domain.credits.pricing import DEFAULT_TIER
from app.ports.blob_storage import StorageError
from app.rendering.overflow import RenderTooLong
from app.rendering.render_service import RenderBusy
from app.services.previews import (
    RerenderUnavailable,
    SessionNotFinished,
    SessionNotFound,
    finished_session,
    render_request,
)

_log = structlog.get_logger("pipeline")

__all__ = [
    "RenderFailed",
    "RerenderUnavailable",
    "SessionNotFinished",
    "SessionNotFound",
    "SwitchResult",
    "switch_template",
]


class RenderFailed(Exception):
    """Raised before the charge, or after it with the tier staying paid: a retry is free."""


@dataclass(frozen=True)
class SwitchResult:
    template_id: str
    paid_tier: str
    charged: int
    balance: int


def _failed(session_id: str, exc: Exception) -> RenderFailed:
    """Logs the type only: the message can carry CV text."""
    _log.error(
        "template_switch.render_failed", session_id=session_id, error_type=type(exc).__name__
    )
    return RenderFailed()


def switch_template(
    c: Container,
    user_id: str,
    session_id: str,
    template_id: str,
    accent: str | None = None,
    locale: str | None = None,
) -> SwitchResult:
    """Charge for a higher tier first, then render the clean PDF through the render cache.

    Raises the errors above, UnknownTemplate, RenderTooLong or the credit errors. The charge is
    keyed by (session, tier), so a retry after a failed render pays nothing more."""
    session = finished_session(c, user_id, session_id)
    template = c.templates.get_active(template_id)
    if template is None:
        raise UnknownTemplate(template_id)
    service = c.credits_service
    # A template that cannot render this CV fails here, before anything is charged. The
    # watermarked render is the one the user just previewed, so it is normally a cache hit.
    try:
        probe = render_request(c, user_id, session, template, accent, locale, watermark=True)
        c.render_service.get_or_render(user_id, session.id, probe)
    except (RenderBusy, RenderTooLong, UnknownTemplate):
        raise
    except (DbConflict, DbUnavailable, StorageError):  # surfaces again in the real render
        pass
    except Exception as exc:
        raise _failed(session.id, exc) from None
    upgrade = service.upgrade(user_id, session.id, str(template["tier"]))
    chosen = str(template["id"])
    try:
        req = render_request(c, user_id, session, template, accent, locale, watermark=False)
        record = c.render_service.get_or_render(user_id, session.id, req)
    except (DbConflict, DbUnavailable, RenderBusy, RenderTooLong, UnknownTemplate):
        raise
    except Exception as exc:
        raise _failed(session.id, exc) from None
    # the look is stored with the template, so preview and download ask for this same file
    c.sessions.update(
        user_id,
        session.id,
        template_id=chosen,
        accent=req.accent,
        locale=req.locale,
        current_render_id=None,
    )
    c.sessions.update_if_rev(user_id, session.id, session.review_rev, current_render_id=record.id)
    return SwitchResult(
        template_id=chosen,
        paid_tier=upgrade.paid_tier or DEFAULT_TIER,
        charged=upgrade.charged,
        balance=service.available(user_id),
    )
