"""Owner routes, for app_metadata.role=admin only. Everyone else gets 404."""

from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import get_container, require_user
from app.container import Container
from app.ports.auth import VerifiedUser
from app.services import admin

router = APIRouter(prefix="/admin")


def require_admin(
    authorization: str = Header(None), c: Container = Depends(get_container)
) -> VerifiedUser:
    user = require_user(c, authorization)
    if not user.is_admin:
        raise HTTPException(status_code=404, detail="Not Found")
    return user


class Generation(BaseModel):
    enabled: bool


class Approve(BaseModel):
    user_ids: list[UUID] = Field(max_length=50)


@router.get("/costs")
def costs(
    days: int = Query(30, ge=1, le=400),
    _: VerifiedUser = Depends(require_admin),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    ops = c.settings.ops
    found = admin.costs(c.admin, c.job_clock.now(), days, c.settings.limits.day_timezone)
    verdict = c.start_guard.check()
    return found | {
        "daily_budget_usd": str(ops.daily_llm_usd),
        "monthly_budget_usd": str(ops.monthly_llm_usd) if ops.monthly_llm_usd else None,
        "generation": asdict(verdict),
    }


@router.get("/sessions/{session_id}/cost")
def session_cost(
    session_id: UUID,
    _: VerifiedUser = Depends(require_admin),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    return {"calls": c.admin.session_calls(str(session_id))}


@router.post("/generation")
def set_generation(
    body: Generation,
    user: VerifiedUser = Depends(require_admin),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    c.ops.set_flag("generation", body.enabled, {})
    c.start_guard.forget()  # acts at once here; other processes within 15 s
    c.audit.write(
        actor=user.user_id,
        action="admin.generation",
        target=None,
        meta={"enabled": body.enabled},
    )
    return {"enabled": body.enabled}


@router.get("/bonuses")
def held_bonuses(
    _: VerifiedUser = Depends(require_admin), c: Container = Depends(get_container)
) -> dict[str, Any]:
    return {"held": c.admin.held_bonuses(100)}


@router.post("/bonuses/approve")
def approve_bonuses(
    body: Approve,
    user: VerifiedUser = Depends(require_admin),
    c: Container = Depends(get_container),
) -> dict[str, Any]:
    approved = admin.approve(c.admin, [str(u) for u in body.user_ids], c.settings.bonus.amount)
    c.audit.write(
        actor=user.user_id, action="admin.bonus_approve", target=None, meta={"count": approved}
    )
    return {"approved": approved}
