"""The person's own account: terms, their data, and deleting it all."""

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.api.deps import get_container, require_user, require_user_id
from app.api.errors import AppError
from app.container import Container
from app.domain.terms import TERMS_VERSION
from app.ports.account import accepted
from app.ports.blob_storage import signed_url_for_user
from app.services import account
from app.services.account_export import EXPORTS_BUCKET, LINK_TTL_S, TooManyExports, build_export

router = APIRouter(prefix="/account")


class AcceptTerms(BaseModel):
    version: str
    over_18: bool


@router.get("")
def show(authorization: str = Header(None), c: Container = Depends(get_container)):
    user = require_user(c, authorization)
    row = c.accounts.get(user.user_id)
    return {
        "email": user.email,
        "terms_version": TERMS_VERSION,
        "terms_accepted": accepted(row),
        "delete_after": row.delete_after,
    }


@router.post("/accept-terms")
def accept_terms(
    body: AcceptTerms,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
):
    user_id = require_user_id(c, authorization)
    if body.version != TERMS_VERSION:
        detail = "The terms have changed. Reload the page and read them again."
        raise AppError("TERMS_OUTDATED", 409, "Terms changed", detail)
    if not body.over_18:
        raise AppError("AGE_REQUIRED", 400, "Age", "You must be 18 or older to use this service.")
    account.accept_terms(c.accounts, user_id, c.job_clock.now())
    return {"terms_accepted": True}


@router.post("/delete")
def delete(authorization: str = Header(None), c: Container = Depends(get_container)):
    user = require_user(c, authorization)
    try:
        after = account.request_deletion(
            c.accounts,
            user.user_id,
            user.auth_time,
            c.job_clock.now(),
            grace_days=c.settings.deletion.grace_days,
        )
    except account.ReauthRequired:
        detail = "Sign in again, then delete your account within 5 minutes."
        raise AppError("REAUTH_REQUIRED", 403, "Sign in again", detail) from None
    except account.JobRunning:
        detail = "Wait for your CV to finish, or stop it, then try again."
        raise AppError("JOB_ACTIVE", 409, "A CV is being made", detail) from None
    return {"delete_after": after}


@router.post("/delete/cancel")
def keep(authorization: str = Header(None), c: Container = Depends(get_container)):
    account.cancel_deletion(c.accounts, require_user_id(c, authorization))
    return {"delete_after": None}


@router.post("/export")
def export(authorization: str = Header(None), c: Container = Depends(get_container)):
    user_id = require_user_id(c, authorization)
    try:
        path = build_export(c.accounts, c.storage, user_id, c.job_clock.now())
    except TooManyExports:
        detail = "You can download your data twice a day."
        raise AppError("EXPORT_LIMIT", 429, "Try again tomorrow", detail) from None
    url = signed_url_for_user(
        c.storage, user_id, EXPORTS_BUCKET, path, LINK_TTL_S, download_name="cv-data.zip"
    )
    return {"url": url, "expires_in": LINK_TTL_S}
