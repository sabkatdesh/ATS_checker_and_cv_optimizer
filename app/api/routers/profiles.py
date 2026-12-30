import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from app.api.deps import get_container, require_user_id
from app.api.errors import AppError
from app.api.idempotency import run_idempotent_async
from app.api.schemas.profiles import ImportCVRequest, ProfileUpdateRequest
from app.api.start_gate import ensure_can_start, require_open_account
from app.container import Container
from app.domain.jobs.errors import JobNotFound
from app.domain.jobs.status import TERMINAL
from app.domain.text.invisible import strip_invisible
from app.ports.jobs import JobRow
from app.ports.repositories import JsonDict
from app.services.job_import import start_import

router = APIRouter()

# By ImportErrorCode. Constant messages only: never the CV text or the provider's error.
_IMPORT_ERRORS: dict[str, tuple[int, str, str]] = {
    "CV_IMPORT_FAILED": (
        422,
        "CV import failed",
        "We could not read this CV. Please check the text and try again.",
    ),
    "CONTENT_REFUSED": (422, "CV import refused", "This CV text could not be processed."),
    "LLM_UNAVAILABLE": (
        503,
        "CV import unavailable",
        "CV import is temporarily unavailable. Please try again shortly.",
    ),
}


@router.get("/profile")
def get_profile(authorization: str = Header(None), c: Container = Depends(get_container)):
    """Get the logged-in user's saved CV profile"""
    user_id = require_user_id(c, authorization)
    profile = c.master_profiles.get_default(user_id)
    return {"profile": profile}


@router.post("/profile")
def update_profile(
    body: ProfileUpdateRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    """
    Save or update CV profile.
    Safe to call multiple times — updates existing profile.
    """
    user_id = require_user_id(c, authorization)

    # Only save fields that were actually sent
    data = {k: v for k, v in body.dict().items() if v is not None}
    if body.render_extras is not None:
        data["render_extras"] = body.render_extras.model_dump(exclude_none=True)

    if not data:
        raise HTTPException(status_code=400, detail="No data provided")

    c.master_profiles.upsert_default(user_id, data)
    return {"message": "Profile saved successfully"}


@router.post("/profile/import-cv", status_code=202)
async def import_cv(
    body: ImportCVRequest,
    authorization: str = Header(None),
    idempotency_key: str | None = Header(None),
    c: Container = Depends(get_container),
):
    """
    Start reading a pasted CV into structured profile data, as a job. Follow it on
    /jobs/{id}/events (or /jobs/{id}), then fetch the profile once from
    /profile/import/{id}/result.
    """
    user_id = await asyncio.to_thread(require_user_id, c, authorization)

    cv_text = strip_invisible(body.cv_text).strip()
    if len(cv_text) < 100:
        raise HTTPException(status_code=400, detail="CV text is too short to parse.")
    if len(cv_text) > 15000:
        raise HTTPException(
            status_code=400, detail="CV text is too long. Please paste up to 15,000 characters."
        )

    async def start() -> tuple[int, JsonDict]:
        require_open_account(await asyncio.to_thread(c.accounts.get, user_id))
        await ensure_can_start(c)
        return 202, {"job_id": await start_import(c, user_id, cv_text, idempotency_key)}

    return await run_idempotent_async(
        c,
        user_id,
        idempotency_key,
        "POST /profile/import-cv",
        {"cv_text": cv_text},  # only its hash is kept
        start,
        required=False,
    )


@router.get("/profile/import/{job_id}/result")
async def import_result(
    job_id: str, authorization: str = Header(None), c: Container = Depends(get_container)
):
    """The imported profile, once: reading it removes it from the server (then 410). 202 while
    the import runs; the import's error once it has failed."""
    user_id = await asyncio.to_thread(require_user_id, c, authorization)
    job = await asyncio.to_thread(c.jobs.get, user_id, job_id)
    if job is None or job.kind != "import_profile":
        raise JobNotFound
    if job.status not in TERMINAL:
        return JSONResponse({"status": job.status}, status_code=202)
    if job.status != "succeeded":
        raise _import_problem(job)
    profile = await asyncio.to_thread(c.jobs.take_result, user_id, job_id, c.job_clock.now())
    if profile is None:
        raise AppError(
            "IMPORT_RESULT_GONE",
            410,
            "Import result gone",
            "This import was already fetched or has expired. Please import the CV again.",
        )
    return {"profile": profile}


def _import_problem(job: JobRow) -> AppError:
    if job.status == "cancelled":
        return AppError("IMPORT_CANCELLED", 409, "CV import cancelled", "This import was stopped.")
    code = job.error_code or ""
    if code in _IMPORT_ERRORS:
        return AppError(code, *_IMPORT_ERRORS[code])
    return AppError(  # lost worker, queue timeout, internal error: trying again may work
        "IMPORT_NOT_FINISHED",
        503,
        "CV import unavailable",
        "The CV import did not finish. Please try again shortly.",
    )
