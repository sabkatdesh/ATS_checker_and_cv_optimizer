"""Re-rendering a finished CV in another template, charging only the tier difference."""

from dataclasses import dataclass

import structlog

from app.adapters.db.errors import DbConflict, DbUnavailable
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.domain.credits.pricing import DEFAULT_TIER
from app.ports.repositories import SessionRow
from app.services.finalize import store_pdf

_log = structlog.get_logger("pipeline")


class SessionNotFound(Exception):
    """Missing, or another user's."""


class SessionNotFinished(Exception):
    """Only a succeeded session was paid for in full; a failed one was refunded."""


class RerenderUnavailable(Exception):
    """The session kept no tailored CV."""


class RenderFailed(Exception):
    """The tier stays paid, so trying again costs nothing."""


@dataclass(frozen=True)
class SwitchResult:
    template_id: str
    paid_tier: str
    charged: int
    balance: int


def _render(c: Container, user_id: str, session: SessionRow, template_id: str) -> str:
    """Render and store the CV; returns the render id. The cover letter is left as it is."""
    profile = c.master_profiles.get_default(user_id) or {}
    try:
        pdf = c.make_pdf_renderer().render(
            cv_data=session.tailored_cv,
            template_id=template_id,
            accent_color=profile.get("accent_color", "#4361ee"),
            bangla=bool(profile.get("bangla_mode", False)),
            domain=session.jd_domain or "general",
        )
        return store_pdf(c, user_id, session.id, "cv", pdf, template_id)
    except (DbConflict, DbUnavailable):
        raise
    except Exception as exc:  # the message can carry CV text: log the type only
        _log.error(
            "template_switch.render_failed", session_id=session.id, error_type=type(exc).__name__
        )
        raise RenderFailed from None


def switch_template(c: Container, user_id: str, session_id: str, template_id: str) -> SwitchResult:
    """Charge for a higher tier first, then render. Raises the errors above, UnknownTemplate
    or the credit errors."""
    session = c.sessions.get(user_id, session_id)
    if session is None:
        raise SessionNotFound
    if session.status != "succeeded":
        raise SessionNotFinished
    if not session.tailored_cv:
        raise RerenderUnavailable
    template = c.templates.get_active(template_id)
    if template is None:
        raise UnknownTemplate(template_id)
    service = c.credits_service
    upgrade = service.upgrade(user_id, session.id, str(template["tier"]))
    chosen = str(template["id"])
    render_id = _render(c, user_id, session, chosen)
    c.sessions.update(user_id, session.id, template_id=chosen, current_render_id=render_id)
    return SwitchResult(
        template_id=chosen,
        paid_tier=upgrade.paid_tier or DEFAULT_TIER,
        charged=upgrade.charged,
        balance=service.available(user_id),
    )
