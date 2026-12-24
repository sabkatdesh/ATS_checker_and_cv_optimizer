"""Renderers that run WeasyPrint in a RenderPool child process.

The child functions are module-level (picklable); each builds its own generator, so the
parent never imports WeasyPrint. Failures are RenderTimeout / RenderFailed, both plain
Exceptions, so finalize treats them like any other failed render.
"""

from typing import Any

from app.rendering.process_pool import RenderPool


def _render_cv(
    cv_data: Any,
    template_id: str,
    accent_color: str | None,
    bangla: bool,
    domain: str | None,
    extras: Any = None,
    photo_data_uri: str | None = None,
) -> bytes:
    from app.rendering.cv_pdf import PDFGenerator

    return PDFGenerator().render(
        cv_data=cv_data,
        template_id=template_id,
        accent_color=accent_color,
        bangla=bangla,
        domain=domain,
        extras=extras,
        photo_data_uri=photo_data_uri,
    )


def _render_letter(cl_data: Any, tone: str, candidate_name: str, bangla: bool) -> bytes:
    from app.rendering.cover_letter_pdf import CoverLetterService

    return CoverLetterService().render_to_pdf(
        cl_data=cl_data, tone=tone, candidate_name=candidate_name, bangla=bangla
    )


class PooledPdfRenderer:
    def __init__(self, pool: RenderPool) -> None:
        self._pool = pool

    def render(
        self,
        cv_data: Any,
        template_id: str = "classic",
        accent_color: str | None = None,
        bangla: bool = False,
        domain: str | None = None,
        extras: Any = None,
        photo_data_uri: str | None = None,
    ) -> bytes:
        return self._pool.render(
            _render_cv, cv_data, template_id, accent_color, bangla, domain, extras, photo_data_uri
        )


class PooledCoverLetterRenderer:
    def __init__(self, pool: RenderPool) -> None:
        self._pool = pool

    def render_to_pdf(
        self, cl_data: Any, tone: str = "formal", candidate_name: str = "", bangla: bool = False
    ) -> bytes:
        return self._pool.render(_render_letter, cl_data, tone, candidate_name, bangla)

    def to_plain_text(self, cl_data: Any, candidate_name: str = "") -> str:
        from app.rendering.cover_letter_pdf import cover_letter_plain_text

        return cover_letter_plain_text(cl_data, candidate_name)
