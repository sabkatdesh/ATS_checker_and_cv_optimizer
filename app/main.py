from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.body_limit import BodyLimitMiddleware
from app.api.errors import install_error_handlers
from app.api.middleware import RequestIdMiddleware
from app.api.rate_limit import RateLimitMiddleware, warn_if_one_ip_bucket
from app.api.routers import (
    account,
    admin,
    billing,
    cover_letters,
    health,
    jd,
    job_events,
    jobs,
    letter_jobs,
    payments,
    photos,
    previews,
    profiles,
    results,
    sessions,
    sessions_credits,
    templates,
    user_settings,
)
from app.api.security_headers import SecurityHeadersMiddleware
from app.container import Container, build_container
from app.observability.logging import configure_logging
from app.observability.sentry import init_sentry

CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]
CORS_HEADERS = [
    "Authorization",
    "Content-Type",
    "Idempotency-Key",
    "Last-Event-ID",
    "X-Device-Id",
    "X-Request-ID",
]


def docs_urls(env: str) -> dict[str, str | None]:
    """The API's own description is for developers: not served to the public."""
    shown = env in ("dev", "test")
    paths = {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {name: path if shown else None for name, path in paths.items()}


def create_app(container: Container | None = None) -> FastAPI:
    container = container or build_container()
    container.validate_llm_config()
    container.validate_pricing_config()  # a bad price list fails at boot
    configure_logging(container.settings.obs)
    init_sentry(container.settings)
    warn_if_one_ip_bucket(container.settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        container.warm_render_pool()
        try:
            yield
        finally:
            await container.aclose_job_clients()
            container.close()

    urls = docs_urls(container.settings.env)
    app = FastAPI(
        title="CV Optimizer API",
        lifespan=lifespan,
        docs_url=urls["docs_url"],
        redoc_url=urls["redoc_url"],
        openapi_url=urls["openapi_url"],
    )
    app.state.container = container
    app.add_middleware(BodyLimitMiddleware)
    # Before CORS, so inside it: preflights are not counted, and a 429 has its CORS headers and id.
    app.add_middleware(
        RateLimitMiddleware,
        limiter=container.limiter,
        settings=container.settings,
        verify=lambda token: container.auth.verify(token),  # built on first use
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=container.settings.api.cors_origins,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(account.router)
    app.include_router(admin.router)
    app.include_router(jd.router)
    app.include_router(profiles.router)
    app.include_router(photos.router)
    app.include_router(previews.router)
    app.include_router(results.router)
    app.include_router(templates.router)
    app.include_router(user_settings.router)
    app.include_router(billing.router)
    app.include_router(payments.router)
    app.include_router(sessions.router)
    app.include_router(sessions_credits.router)
    app.include_router(cover_letters.router)
    app.include_router(letter_jobs.router)
    app.include_router(jobs.router)
    app.include_router(job_events.router)
    return app


app = create_app()
