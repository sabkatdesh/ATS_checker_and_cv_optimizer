"""A finished CV: what changed, the person's decisions, and the download."""

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header

from app.api.deps import get_container, require_user_id
from app.api.errors import AppError
from app.api.routers.previews import render_errors
from app.api.schemas.results import ReviewPatch
from app.container import Container
from app.rendering.overflow import RenderTooLong
from app.rendering.process_pool import RenderFailed, RenderTimeout
from app.rendering.render_service import RenderBusy
from app.services import downloads, previews, review
from app.services.letter_review import LetterUnchecked
from app.services.result_view import result_view

router = APIRouter()


def _not_finished() -> AppError:
    return AppError(
        "SESSION_NOT_FINISHED", 409, "Not finished", "This is ready once the CV is finished."
    )


def _problem(exc: Exception) -> AppError:
    """Constant messages only: these errors can carry CV text."""
    match exc:
        case previews.SessionNotFinished():
            return _not_finished()
        case previews.RerenderUnavailable():
            return AppError(
                "RERENDER_UNAVAILABLE",
                409,
                "Cannot re-render",
                "This CV cannot be rendered again. Start a new generation.",
            )
        case review.ReviewConflict():
            return AppError(
                "REVIEW_CONFLICT",
                409,
                "Changed elsewhere",
                "This CV was changed in another tab.",
                rev=exc.rev,
            )
        case review.LineUnknown():
            return AppError("LINE_UNKNOWN", 422, "Unknown line", "Reload and try again.")
        case review.ClaimUnknown():
            return AppError("CLAIM_UNKNOWN", 422, "Unknown item", "Reload and try again.")
        case review.ClaimNotRemovable():
            return AppError(
                "CLAIM_NOT_REMOVABLE",
                422,
                "Cannot remove",
                "Keep this item, or edit the line it is in.",
            )
        case review.TextInvalid():
            return AppError(
                "TEXT_INVALID",
                422,
                "Text not accepted",
                "Write up to 2,000 characters, or remove the line.",
                line_id=exc.line_id,
            )
        case LetterUnchecked():
            detail = "Check the marked sentences in your letter first."
            return AppError("LETTER_UNCHECKED", 409, "Check the letter", detail)
        case downloads.ClaimsUnresolved():
            return AppError(
                "CLAIMS_UNRESOLVED",
                409,
                "Check the flagged items",
                "Keep or remove each flagged item before downloading.",
                open=exc.open,
            )
        case downloads.LetterMissing():
            return AppError("LETTER_NOT_FOUND", 404, "No cover letter")
        case _:
            return render_errors(exc)


_ERRORS = (
    previews.SessionNotFound,
    previews.SessionNotFinished,
    previews.RerenderUnavailable,
    review.ReviewConflict,
    review.LineUnknown,
    review.ClaimUnknown,
    review.ClaimNotRemovable,
    review.TextInvalid,
    downloads.ClaimsUnresolved,
    downloads.LetterMissing,
    LetterUnchecked,
    RenderTooLong,
    RenderBusy,
    RenderFailed,
    RenderTimeout,
)


def _guarded(call: Callable[[], Any]) -> Any:
    try:
        return call()
    except _ERRORS as exc:
        raise _problem(exc) from None


@router.get("/sessions/{session_id}/result")
def get_result(
    session_id: str,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    user_id = require_user_id(c, authorization)
    return _guarded(lambda: result_view(review.load(c, user_id, session_id)))


@router.patch("/sessions/{session_id}/review")
def save_review(
    session_id: str,
    body: ReviewPatch,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    user_id = require_user_id(c, authorization)
    return _guarded(
        lambda: result_view(review.save(c, user_id, session_id, body.rev, body.lines, body.claims))
    )


@router.get("/sessions/{session_id}/download")
def download(
    session_id: str,
    kind: Literal["cv", "cover_letter"] = "cv",
    authorization: str = Header(None),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    user_id = require_user_id(c, authorization)
    make = downloads.cv_download if kind == "cv" else downloads.letter_download
    return _guarded(lambda: asdict(make(c, user_id, session_id)))
