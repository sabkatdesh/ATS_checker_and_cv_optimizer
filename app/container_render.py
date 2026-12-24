"""Container mixin: profile photos and the preview/switch render service."""

import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

import structlog

from app.adapters.db.photo_repo import PgPhotoRepo
from app.config.settings import AppSettings
from app.ports.blob_storage import BlobStorage
from app.ports.photos import PhotoRepo
from app.ports.repositories import RenderRepo
from app.rendering.process_pool import RenderPool
from app.rendering.render_job import warm_child
from app.rendering.render_service import RenderService
from app.services.photos import PhotoService

_log = structlog.get_logger("render")

if TYPE_CHECKING:
    from psycopg_pool import ConnectionPool


class RenderWiring:
    """Needs the host's settings, lock, pool, storage and renders repo."""

    settings: AppSettings
    _lock: AbstractContextManager[Any]

    if TYPE_CHECKING:

        @property
        def pool(self) -> "ConnectionPool": ...

        @property
        def storage(self) -> BlobStorage: ...

        @property
        def renders(self) -> RenderRepo: ...

        _render_pool: RenderPool | None  # the worker's own, from the jobs wiring

    def _init_render(
        self, photo_repo: PhotoRepo | None, render_service: RenderService | None
    ) -> None:
        self._photo_repo = photo_repo
        self._render_service = render_service
        self._api_pool: RenderPool | None = None

    @property
    def photos(self) -> PhotoService:
        with self._lock:  # the service holds no state, so it is built per use
            self._photo_repo = self._photo_repo or PgPhotoRepo(self.pool)
            ttl = self.settings.storage.signed_url_ttl_s
            return PhotoService(self.storage, self._photo_repo, ttl)

    @property
    def render_service(self) -> RenderService:
        with self._lock:
            if self._render_service is None:
                cfg = self.settings.render
                pool = self._render_pool
                workers = self.settings.queue.max_jobs
                if pool is None:
                    workers = max(cfg.api_pool_size, 1)
                    if cfg.api_pool_size > 0:
                        pool = self._api_pool = RenderPool(
                            max_workers=cfg.api_pool_size,
                            timeout_s=cfg.timeout_s,
                            initializer=warm_child,
                        )
                self._render_service = RenderService(
                    self.storage,
                    self.renders,
                    pool,
                    max_waiting=cfg.max_waiting,
                    workers=workers,
                )
            return self._render_service

    def run_isolated(self, fn: Callable[[bytes], bytes], data: bytes) -> bytes:
        """Run an untrusted-input parser in the render child; inline where there is no pool."""
        _ = self.render_service  # builds the pool
        pool = self._render_pool or self._api_pool
        return fn(data) if pool is None else pool.render(fn, data)

    def warm_render_pool(self) -> None:
        """Start the render child now so the first preview does not pay for the imports.
        Runs in the background and never fails startup."""
        if self.settings.render.api_pool_size > 0:
            threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self) -> None:
        try:
            self.render_service.warm()
        except Exception as exc:  # the first real render will warm it instead
            _log.warning("render.warm_failed", error_type=type(exc).__name__)

    def close_render(self) -> None:
        pool, self._api_pool = self._api_pool, None
        if pool is not None:
            pool.close()
