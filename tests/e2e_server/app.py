"""The real API, pipeline and renderer with a fake model and in-memory storage, for the browser
tests. Test only: it lives under tests/ and listens on 127.0.0.1.

    uv run python -m tests.e2e_server.app
"""

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.llm import registry
from app.config.settings import AppSettings
from app.container import Container
from app.main import create_app
from app.ports.rate_limit import RateDecision
from app.rendering.catalog import RegistryTemplateRepo
from app.rendering.registry import load_registry
from app.rendering.render_service import RenderService
from app.workers import reaper_rules
from tests.e2e_server.auth import SECRET, auth_router, user_id
from tests.e2e_server.blobs import ServedBlobStorage, files_router
from tests.e2e_server.scenarios import ScenarioTransport
from tests.fakes.backend import FakeBackend, fund
from tests.fakes.job_worker import worker_handlers

PORT = int(os.environ.get("E2E_API_PORT", "4191"))
# Where the browser reaches this server: the preview server passes /api through to it.
PUBLIC = os.environ.get("E2E_PUBLIC_API", "http://localhost:4180/api")
SUPABASE = f"http://localhost:{PORT}"
WEB = os.environ.get("E2E_WEB_ORIGIN", "http://localhost:4180")
log = logging.getLogger(__name__)
MARKED = ("slow", "llm-fails", "unsupported")
_PROFILE = Path(__file__).resolve().parents[1] / "fixtures" / "profiles" / "jane_example.json"


class _Unlimited:
    async def hit(self, bucket: str, limit: int, window_s: int) -> RateDecision:
        return RateDecision(allowed=True, retry_after_s=0)


def build() -> FastAPI:
    AppSettings.model_config["env_file"] = None
    registry.DEFAULT_FACTORIES["fake"] = lambda _settings: ScenarioTransport()  # type: ignore[index]
    settings = AppSettings(
        _env_file=None,
        env="test",
        llm={"default_provider": "fake"},
        auth={"supabase_url": SUPABASE, "hs256_secret": SECRET},
        # One worker loop for each slot: the in-memory queue drops a job the gate turns away.
        queue={"max_jobs": 8},
        # The browser calls sign-in on this port from the app's own.
        api={"cors_origins": [WEB]},
    )
    backend = FakeBackend()
    backend.storage = ServedBlobStorage(PUBLIC)
    backend.templates = RegistryTemplateRepo(load_registry())  # type: ignore[assignment]
    repos = {
        **backend.repos(),
        "render_service": RenderService(backend.storage, backend.renders, None),
    }
    repos.pop("auth")  # the real verifier, built from the settings
    # Every browser shares one address, so per-address limits would fail tests at random.
    repos["job_ports"] = replace(repos["job_ports"], limiter=_Unlimited())
    container = Container(settings, **repos)
    seen: set[str] = set()

    def new_user(uid: str, email: str) -> None:
        if uid in seen:
            return
        seen.add(uid)
        scenario = email.split("@")[0].split("+")[0]
        fund(backend, uid, 3 if scenario == "poor" else 100)
        if scenario != "new":
            profile = json.loads(_PROFILE.read_text("utf-8"))
            if scenario in MARKED:  # the model sees the profile, so the marker reaches it
                profile["summary"] = f"{profile.get('summary', '')} [e2e:{scenario}]"
            if scenario == "long":  # a 60-character name and Bangla, to stress narrow screens
                profile["full_name"] = (
                    "Mohammad Abdullah Al Mamun Chowdhury Siddiquee Rahman Sarker"
                )
                profile["summary"] = "আমি পাঁচ বছর ধরে পেমেন্ট পাইপলাইন চালু রাখছি। " * 3
            backend.master_profiles.upsert_default(uid, profile)

    app = create_app(container)
    # This server also plays Supabase, whose sign-in library sends headers of its own. Added
    # last, so it answers those preflights before the API's stricter list sees them.
    app.add_middleware(
        CORSMiddleware, allow_origins=[WEB], allow_methods=["*"], allow_headers=["*"]
    )
    app.include_router(auth_router(f"{SUPABASE}/auth/v1", new_user))
    app.include_router(files_router(backend.storage))

    @app.post("/__test__/expire")
    async def expire(email: str) -> dict[str, int]:
        """Runs the real expiry rule on one person's jobs as if the answer deadline had passed.
        The clock stays put: other tests run beside this one."""
        later = datetime.now(UTC) + timedelta(hours=49)
        owner = user_id(email)
        waiting = [j for j in backend.jobs.awaiting_expired(later) if j.user_id == owner]
        for job in waiting:
            await reaper_rules._expired(container, job)
        return {"expired": len(waiting)}

    served = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def with_workers(target: FastAPI) -> AsyncIterator[None]:
        async with served(target):
            handlers = worker_handlers(container)

            async def work() -> None:
                me = asyncio.current_task()
                assert me is not None
                while True:
                    # A stopped or failed job raises here; the worker must outlive it.
                    try:
                        await container.queue.run_until_idle(handlers)  # type: ignore[attr-defined]
                    except asyncio.CancelledError:
                        if me.cancelling():
                            raise
                    except Exception:
                        log.exception("e2e.job_crashed")
                    await asyncio.sleep(0.1)

            tasks = [asyncio.create_task(work()) for _ in range(settings.queue.max_jobs)]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    app.router.lifespan_context = with_workers
    return app


if __name__ == "__main__":
    uvicorn.run(build(), host="127.0.0.1", port=PORT, log_level="warning")
