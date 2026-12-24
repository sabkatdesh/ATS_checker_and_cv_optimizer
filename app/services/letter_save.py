"""Save an edited cover letter: render it first, so a failed render changes nothing."""

import structlog

from app.adapters.db.errors import DbConflict
from app.container import Container
from app.domain.text.invisible import strip_invisible
from app.ports.repositories import COVER_LETTER_RENDER, SessionRow
from app.rendering.pdf_text import page_count
from app.rendering.render_service import RenderBusy
from app.services.finalize import store_pdf
from app.services.letter_text import letter_from_text

_log = structlog.get_logger("pipeline")
MAX_LETTER_CHARS = 6000


class LetterEmpty(Exception):
    pass


class LetterTooLong(Exception):
    pass


class LetterRenderFailed(Exception):
    pass


def save_letter(c: Container, user_id: str, session: SessionRow, text: str) -> int:
    """Returns the page count of the new PDF."""
    text = strip_invisible(text).strip()
    if not text:
        raise LetterEmpty
    if len(text) > MAX_LETTER_CHARS:
        raise LetterTooLong
    bangla = session.locale == "bn" or any("\u0980" <= ch <= "\u09ff" for ch in text)
    try:
        pdf = c.make_cover_letter_renderer().render_to_pdf(
            cl_data=letter_from_text(text),
            tone=str(session.options.get("cover_letter_tone") or "formal"),
            candidate_name="",  # already in the text
            bangla=bangla,
        )
    except RenderBusy:
        raise
    except Exception as exc:  # the type only: the message can quote the letter
        _log.error("letter_save.render_failed", error_type=type(exc).__name__)
        raise LetterRenderFailed from None
    try:
        store_pdf(c, user_id, session.id, "cover_letter", pdf, COVER_LETTER_RENDER)
    except DbConflict:  # the same bytes are already recorded for this session
        _log.info("letter_save.render_row_exists")
    c.sessions.update(user_id, session.id, cover_letter_text=text)
    return page_count(pdf)
