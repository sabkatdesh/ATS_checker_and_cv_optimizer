from fastapi import APIRouter, Depends

from app.api.deps import get_container
from app.api.errors import AppError
from app.container import Container
from app.services.health import check_health

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _report(c: Container, *, deep: bool) -> dict[str, str]:
    parts = check_health(c, deep=deep)
    if parts["db"] != "ok":
        raise AppError("DB_DOWN", 503, "Database unavailable", "The database is not reachable.")
    failed = ", ".join(f"{name}: {state}" for name, state in parts.items() if state != "ok")
    if failed:
        raise AppError("NOT_READY", 503, "Not ready", failed)
    return parts


@router.get("/health/ready")
def health_ready(c: Container = Depends(get_container)) -> dict[str, str]:
    return _report(c, deep=False)


@router.get("/health/deep")
def health_deep(c: Container = Depends(get_container)) -> dict[str, str]:
    return _report(c, deep=True) | {"release": c.settings.obs.release or "unset"}


@router.get("/")
def health_check():
    """Simple check to confirm API is running"""
    return {"status": "CV Optimizer API is running"}
