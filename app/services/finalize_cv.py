"""The CV a finished run hands over: the same render the preview shows, else Classic."""

import logging
from dataclasses import dataclass

from app.adapters.db.errors import DbConflict, DbFailure, DbInvalidData, DbUnavailable
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.ports.blob_storage import StorageError
from app.ports.repositories import JsonDict, SessionRow
from app.rendering.overflow import RenderTooLong
from app.rendering.process_pool import RenderFailed, RenderTimeout
from app.services.previews import build_request

logger = logging.getLogger(__name__)
FALLBACK_TEMPLATE = "classic"


@dataclass(frozen=True)
class CvRender:
    delivered: bool
    template_id: str
    render_id: str | None = None
    fallback: bool = False  # Classic instead of the chosen template
    error_code: str = "RENDER_FAILED"
    accent: str | None = None  # the look it was made with, stored so it can be made again
    locale: str | None = None


def render_cv(
    c: Container,
    user_id: str,
    thread_id: str,
    session: SessionRow,
    cv: JsonDict,
    profile: JsonDict,
    accent: str | None,
    locale: str,
) -> CvRender:
    """Render the template priced at Start; on a render error, Classic once. A database or
    storage outage is not the template's fault and is never answered with another template.

    `profile` is the current one (photo, personal details); `accent` and `locale` are Start's."""
    profile = {**profile, "accent_color": accent}
    chosen = session.template_id or FALLBACK_TEMPLATE
    failures: list[Exception] = []
    for template_id in (chosen, FALLBACK_TEMPLATE):
        fallback = template_id != chosen
        try:
            template = c.templates.get_active(template_id)
            if template is None:
                raise UnknownTemplate(template_id)
            request = build_request(
                c,
                user_id,
                cv=cv,
                profile=profile,
                template=template,
                accent=accent,
                locale=locale,
                watermark=False,
            )
            try:
                record = c.render_service.get_or_render(user_id, thread_id, request)
            except (RenderTimeout, RenderFailed):
                if fallback:
                    raise
                # a slow or crashed child is often a one-off: not worth losing the template
                record = c.render_service.get_or_render(user_id, thread_id, request)
            return CvRender(
                True, template_id, record.id, fallback, accent=accent, locale=request.locale
            )
        except DbConflict:
            logger.warning("[PDF] Render row conflict for %s; no PDF link recorded", thread_id)
            return CvRender(True, template_id, None, fallback, accent=accent, locale=locale)
        except (DbUnavailable, DbFailure, DbInvalidData, StorageError):
            logger.exception("[PDF] Could not store the CV for %s", thread_id)
            return CvRender(False, chosen)
        except Exception as exc:
            logger.exception("[PDF] Generation failed for %s", thread_id)
            failures.append(exc)
    too_long = all(isinstance(e, RenderTooLong) for e in failures)
    return CvRender(False, chosen, error_code="CV_TOO_LONG" if too_long else "RENDER_FAILED")
