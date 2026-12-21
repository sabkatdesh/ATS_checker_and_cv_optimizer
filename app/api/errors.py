from typing import Any

import psycopg
import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.adapters.db.errors import DbConflict, DbInvalidData, DbUnavailable
from app.domain.jobs.errors import (
    ConcurrencyLimited,
    CreationRateLimited,
    JobNotCancellable,
    JobNotFound,
    SessionNotAwaitingInput,
)
from app.ports.queue import QueueUnavailable

_log = structlog.get_logger("api")


class AppError(Exception):
    def __init__(
        self, code: str, status: int, title: str, detail: str | None = None, **extras: Any
    ) -> None:
        super().__init__(detail or title)
        self.code = code
        self.status = status
        self.title = title
        self.detail = detail
        self.extras = extras


def problem_response(request: Request, exc: AppError) -> JSONResponse:
    body = {
        "type": f"/problems/{exc.code.lower().replace('_', '-')}",
        "title": exc.title,
        "status": exc.status,
        "code": exc.code,
        "detail": exc.detail,
        "request_id": getattr(request.state, "request_id", None),
        **exc.extras,
    }
    retry_after = exc.extras.get("retry_after")
    headers = {"Retry-After": str(retry_after)} if isinstance(retry_after, int) else None
    return JSONResponse(
        body, status_code=exc.status, media_type="application/problem+json", headers=headers
    )


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101
    return problem_response(request, exc)


async def _handle_queue_unavailable(request: Request, exc: Exception) -> JSONResponse:
    return await _handle_app_error(
        request,
        AppError("QUEUE_UNAVAILABLE", 503, "Service unavailable", "Please try again shortly."),
    )


async def _handle_concurrency_limited(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ConcurrencyLimited)  # noqa: S101
    detail = f"You can run {exc.limit} generation(s) at once. Wait for one to finish."
    error = AppError(
        "CONCURRENCY_LIMIT", 429, "Too many generations", detail, retry_after=exc.retry_after_s
    )
    return await _handle_app_error(request, error)


async def _handle_creation_rate_limited(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, CreationRateLimited)  # noqa: S101
    detail = f"You can start {exc.limit} jobs an hour. Try again later."
    error = AppError(
        "RATE_LIMITED", 429, "Too many requests", detail, retry_after=exc.retry_after_s
    )
    return await _handle_app_error(request, error)


# Job-state refusals: exception -> (code, status, title, detail).
_JOB_PROBLEMS: dict[type[Exception], tuple[str, int, str, str]] = {
    JobNotFound: ("JOB_NOT_FOUND", 404, "Not found", "No such job."),
    JobNotCancellable: (
        "JOB_NOT_CANCELLABLE",
        409,
        "Cannot cancel",
        "This generation can no longer be stopped.",
    ),
    SessionNotAwaitingInput: (
        "SESSION_NOT_AWAITING_INPUT",
        409,
        "Not waiting for input",
        "This generation is no longer waiting for your answers.",
    ),
}


async def _handle_job_problem(request: Request, exc: Exception) -> JSONResponse:
    code, status, title, detail = _JOB_PROBLEMS[type(exc)]
    return await _handle_app_error(request, AppError(code, status, title, detail))


async def _handle_db_unavailable(request: Request, exc: Exception) -> JSONResponse:
    return await _handle_app_error(
        request,
        AppError("DB_UNAVAILABLE", 503, "Service unavailable", "Please try again shortly."),
    )


async def _handle_db_conflict(request: Request, exc: Exception) -> JSONResponse:
    return await _handle_app_error(
        request, AppError("DB_CONFLICT", 409, "Conflict", "Please retry the request.")
    )


async def _handle_db_invalid_data(request: Request, exc: Exception) -> JSONResponse:
    return await _handle_app_error(
        request,
        AppError("DB_INVALID_DATA", 422, "Invalid data", "The request contains an invalid value."),
    )


async def _handle_db_integrity(request: Request, exc: Exception) -> JSONResponse:
    _log_db_error(exc)
    return await _handle_db_conflict(request, exc)


async def _handle_db_data(request: Request, exc: Exception) -> JSONResponse:
    _log_db_error(exc)
    return await _handle_db_invalid_data(request, exc)


def _log_db_error(exc: Exception) -> None:
    """Type and SQLSTATE only; the message can carry a DSN or row data."""
    _log.error(
        "request.db_error", error_type=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None)
    )


async def _handle_db_operational(request: Request, exc: Exception) -> JSONResponse:
    _log_db_error(exc)
    return await _handle_db_unavailable(request, exc)


async def _handle_invalid_request(request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's 422 without the parts that echo what was sent (`input`, `ctx`): it may be a CV."""
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    detail = [{key: e[key] for key in ("type", "loc", "msg")} for e in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


async def _handle_unhandled(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, psycopg.Error):
        _log_db_error(exc)
    else:
        _log.error("request.unhandled", error_type=type(exc).__name__)
    return await _handle_app_error(
        request, AppError("INTERNAL_ERROR", 500, "Internal error", "Something went wrong.")
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_invalid_request)
    app.add_exception_handler(DbUnavailable, _handle_db_unavailable)
    app.add_exception_handler(DbConflict, _handle_db_conflict)
    app.add_exception_handler(DbInvalidData, _handle_db_invalid_data)
    app.add_exception_handler(QueueUnavailable, _handle_queue_unavailable)
    app.add_exception_handler(ConcurrencyLimited, _handle_concurrency_limited)
    app.add_exception_handler(CreationRateLimited, _handle_creation_rate_limited)
    for job_problem in _JOB_PROBLEMS:
        app.add_exception_handler(job_problem, _handle_job_problem)
    app.add_exception_handler(psycopg.IntegrityError, _handle_db_integrity)
    app.add_exception_handler(psycopg.DataError, _handle_db_data)
    app.add_exception_handler(psycopg.OperationalError, _handle_db_operational)
    app.add_exception_handler(Exception, _handle_unhandled)
