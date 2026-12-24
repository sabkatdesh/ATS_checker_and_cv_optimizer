"""Re-rendering a finished CV in another template, charging only the tier difference."""

from dataclasses import dataclass

import structlog

from app.adapters.db.errors import DbConflict, DbUnavailable
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.domain.credits.pricing import DEFAULT_TIER
from app.rendering.overflow import RenderTooLong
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
    """The tier stays paid, so trying again costs nothing."""


@dataclass(frozen=True)
class SwitchResult:
    template_id: str
    paid_tier: str
    charged: int
    balance: int


def switch_template(c: Container, user_id: str, session_id: str, template_id: str) -> SwitchResult:
    """Charge for a higher tier first, then render the clean PDF through the render cache.

    Raises the errors above, UnknownTemplate, RenderTooLong or the credit errors. The charge is
    keyed by (session, tier), so a retry after a failed render pays nothing more."""
    session = finished_session(c, user_id, session_id)
    template = c.templates.get_active(template_id)
    if template is None:
        raise UnknownTemplate(template_id)
    service = c.credits_service
    # A CV too long for any page budget fails here, before anything is charged. The watermarked
    # render is the one the user just previewed, so it is normally a cache hit.
    try:
        probe = render_request(c, user_id, session, template, None, None, watermark=True)
        c.render_service.get_or_render(user_id, session.id, probe)
    except RenderTooLong:
        raise
    except Exception:  # noqa: S110 - anything else surfaces again, typed, in the real render
        pass
    upgrade = service.upgrade(user_id, session.id, str(template["tier"]))
    chosen = str(template["id"])
    try:
        req = render_request(c, user_id, session, template, None, None, watermark=False)
        record = c.render_service.get_or_render(user_id, session.id, req)
    except (DbConflict, DbUnavailable, RenderTooLong, UnknownTemplate):
        raise
    except Exception as exc:  # the message can carry CV text: log the type only
        _log.error(
            "template_switch.render_failed", session_id=session.id, error_type=type(exc).__name__
        )
        raise RenderFailed from None
    c.sessions.update(user_id, session.id, template_id=chosen, current_render_id=record.id)
    return SwitchResult(
        template_id=chosen,
        paid_tier=upgrade.paid_tier or DEFAULT_TIER,
        charged=upgrade.charged,
        balance=service.available(user_id),
    )
