"""The CV a finished run hands over: the same render the preview shows, else Classic."""

import logging
from dataclasses import dataclass

from app.adapters.db.errors import DbConflict, DbUnavailable
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.ports.blob_storage import StorageError
from app.ports.repositories import JsonDict, SessionRow
from app.rendering.overflow import RenderTooLong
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


def render_cv(
    c: Container,
    user_id: str,
    thread_id: str,
    session: SessionRow,
    cv: JsonDict,
    profile: JsonDict,
) -> CvRender:
    """Render the template priced at Start; on a render error, Classic once. A database or
    storage outage is not the template's fault and is never answered with another template."""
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
                accent=session.accent,
                locale=session.locale,
                watermark=False,
            )
            record = c.render_service.get_or_render(user_id, thread_id, request)
            return CvRender(True, template_id, record.id, fallback)
        except DbConflict:
            logger.warning("[PDF] Render row conflict for %s; no PDF link recorded", thread_id)
            return CvRender(True, template_id, None, fallback)
        except (DbUnavailable, StorageError):
            logger.exception("[PDF] Could not store the CV for %s", thread_id)
            return CvRender(False, chosen)
        except Exception as exc:
            logger.exception("[PDF] Generation failed for %s", thread_id)
            failures.append(exc)
    too_long = all(isinstance(e, RenderTooLong) for e in failures)
    return CvRender(False, chosen, error_code="CV_TOO_LONG" if too_long else "RENDER_FAILED")
