"""Preview a finished CV in any template; the PDF only exists for templates already paid for."""

from dataclasses import dataclass
from typing import Any

from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.domain.credits.pricing import DEFAULT_TIER
from app.ports.blob_storage import RENDERS_BUCKET, signed_url_for_user
from app.ports.repositories import JsonDict, SessionRow
from app.rendering.extras import extras_from_profile
from app.rendering.render_service import RenderRecord, RenderRequest

TIER_RANK = {"standard": 0, "designed": 1, "premium": 2}


class SessionNotFound(Exception):
    """Missing, or another user's."""


class SessionNotFinished(Exception):
    """Only a succeeded session has a CV to show."""


class RerenderUnavailable(Exception):
    """The session kept no tailored CV."""


@dataclass(frozen=True)
class Preview:
    render_id: str
    template_id: str
    page_count: int
    pages: list[str]
    thumbnail_url: str
    pdf_url: str | None
    watermarked: bool
    warnings: list[str]
    cached: bool
    render_ms: int


def finished_session(c: Container, user_id: str, session_id: str) -> SessionRow:
    session = c.sessions.get(user_id, session_id)
    if session is None:
        raise SessionNotFound
    if session.status != "succeeded":
        raise SessionNotFinished
    if not session.tailored_cv:
        raise RerenderUnavailable
    return session


def build_request(
    c: Container,
    user_id: str,
    *,
    cv: JsonDict,
    profile: JsonDict,
    template: dict[str, Any],
    accent: str | None,
    locale: str | None,
    watermark: bool,
) -> RenderRequest:
    """The one way a CV is turned into a page: preview, switch, download and the finished run
    all come here, so equal inputs give one cached file. `profile` is the current one: it
    supplies the accent and language when none is given, the photo and the personal details."""
    wants_bn = bool(profile.get("bangla_mode", False))
    return RenderRequest(
        template_id=str(template["id"]),
        cv=cv,
        locale=locale or ("bn" if wants_bn else "en"),
        accent=accent or profile.get("accent_color"),
        watermark=watermark,
        extras=extras_from_profile(profile),
        # a clean PDF is the product: an unreadable photo fails it rather than being dropped
        photo=c.photos.payload(user_id, strict=not watermark) if template.get("photo") else None,
    )


def render_request(
    c: Container,
    user_id: str,
    session: SessionRow,
    template: dict[str, Any],
    accent: str | None,
    locale: str | None,
    *,
    watermark: bool,
) -> RenderRequest:
    """A finished session's stored CV, in the look it was made with unless another is asked."""
    profile = c.master_profiles.get_default(user_id) or {}
    if session.locale is not None:  # the look was recorded: the profile's accent is not it
        profile = {**profile, "accent_color": None}
    return build_request(
        c,
        user_id,
        cv=dict(session.tailored_cv or {}),
        profile=profile,
        template=template,
        accent=accent or session.accent,
        locale=locale or session.locale,
        watermark=watermark,
    )


def is_paid(session: SessionRow, template: dict[str, Any]) -> bool:
    paid = TIER_RANK.get(session.paid_tier or DEFAULT_TIER, 0)
    return TIER_RANK.get(str(template["tier"]), 0) <= paid


def preview(
    c: Container,
    user_id: str,
    session_id: str,
    template_id: str,
    accent: str | None = None,
    locale: str | None = None,
) -> Preview:
    session = finished_session(c, user_id, session_id)
    template = c.templates.get_active(template_id)
    if template is None:
        raise UnknownTemplate(template_id)
    req = render_request(
        c, user_id, session, template, accent, locale, watermark=not is_paid(session, template)
    )
    record = c.render_service.get_or_render(user_id, session.id, req)
    current = template_id == session.template_id and not record.watermarked
    if current and record.id != session.current_render_id:
        c.sessions.update_if_rev(
            user_id, session.id, session.review_rev, current_render_id=record.id
        )
    return to_preview(c, user_id, record, blocked=session.open_claims > 0)


def to_preview(
    c: Container, user_id: str, record: RenderRecord, *, blocked: bool = False
) -> Preview:
    """`blocked` withholds the PDF link while a hard claim is undecided."""
    ttl = c.settings.storage.signed_url_ttl_s

    def sign(path: str) -> str:
        return signed_url_for_user(c.storage, user_id, RENDERS_BUCKET, path, ttl)

    return Preview(
        render_id=record.id,
        template_id=record.template_id,
        page_count=record.page_count,
        pages=[sign(p) for p in record.page_paths],
        thumbnail_url=sign(record.thumbnail_path),
        pdf_url=sign(record.pdf_path) if record.pdf_path and not blocked else None,
        watermarked=record.watermarked,
        warnings=record.warnings,
        cached=record.cached,
        render_ms=record.render_ms,
    )
