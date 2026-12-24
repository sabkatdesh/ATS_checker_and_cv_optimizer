import asyncio

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.api.deps import get_container, require_user_id
from app.api.errors import AppError
from app.container import Container
from app.domain.credits.errors import UnknownTemplate
from app.rendering.overflow import RenderTooLong
from app.rendering.process_pool import RenderFailed, RenderTimeout
from app.rendering.render_service import RenderBusy
from app.services import previews

router = APIRouter()


class PreviewRequest(BaseModel):
    template_id: str = Field(max_length=60)
    accent: str | None = Field(default=None, max_length=20)
    locale: str | None = Field(default=None, pattern="^(en|bn)$")


class PreviewResponse(BaseModel):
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


def render_errors(exc: Exception) -> AppError:
    """The API error for a failed render. Messages are constant: render errors can quote CV text."""
    if isinstance(exc, previews.SessionNotFound):
        return AppError("SESSION_NOT_FOUND", 404, "Session not found")
    if isinstance(exc, previews.SessionNotFinished | previews.RerenderUnavailable):
        return AppError(
            "RERENDER_UNAVAILABLE",
            409,
            "Preview unavailable",
            "This session has no finished CV to preview.",
        )
    if isinstance(exc, UnknownTemplate):
        return AppError("TEMPLATE_UNKNOWN", 422, "Unknown template", "Choose one of the templates.")
    if isinstance(exc, RenderTooLong):
        return AppError(
            "RENDER_TOO_LONG",
            422,
            "CV too long",
            "This CV is too long for any template. Shorten it and try again.",
        )
    if isinstance(exc, RenderBusy):
        return AppError(
            "RENDER_BUSY", 503, "Busy", "Previews are busy. Try again in a moment.", retry_after=2
        )
    if isinstance(exc, RenderFailed) and exc.error_type == "RenderTooLong":
        return render_errors(RenderTooLong(0))
    return AppError("RENDER_FAILED", 502, "Preview failed", "The preview could not be made.")


@router.post("/sessions/{session_id}/preview", response_model=PreviewResponse)
async def preview_session(
    session_id: str,
    body: PreviewRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
) -> previews.Preview:
    """Rasterised pages of the session's CV in a template. A template above the session's paid
    tier gets watermarked pages and no PDF; switching (and paying) unlocks the PDF."""
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    try:
        return await asyncio.to_thread(
            previews.preview, c, user_id, session_id, body.template_id, body.accent, body.locale
        )
    except (
        previews.SessionNotFound,
        previews.SessionNotFinished,
        previews.RerenderUnavailable,
        UnknownTemplate,
        RenderTooLong,
        RenderBusy,
        RenderFailed,
        RenderTimeout,
    ) as exc:
        raise render_errors(exc) from None
