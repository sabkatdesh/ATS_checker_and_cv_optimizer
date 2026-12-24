"""Render a CV once per distinct input: look up the cache, render on a miss, store the result."""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import structlog

from app.ports.blob_storage import RENDERS_BUCKET, BlobStorage
from app.ports.repositories import JsonDict, RenderRepo
from app.rendering.accent import validate_accent
from app.rendering.cache_key import render_key
from app.rendering.extras import RenderExtras
from app.rendering.overflow import RenderTooLong
from app.rendering.registry import load_registry
from app.rendering.render_job import RenderJobInput, RenderJobOutput, run_render_job
from app.rendering.view_model import build_view

_log = structlog.get_logger("render")
PDF = "application/pdf"
WEBP = "image/webp"


def _noop() -> bool:
    return True


class RenderBusy(Exception):
    """Too many renders are queued: the caller should retry shortly."""


class JobRunner(Protocol):
    def render(self, fn: Callable[..., Any], *args: Any) -> Any: ...


@dataclass(frozen=True)
class PhotoPayload:
    sha256: str
    data_uri: str


@dataclass(frozen=True)
class RenderRequest:
    template_id: str
    cv: dict[str, Any]
    locale: str = "en"
    accent: str | None = None
    watermark: bool = False
    extras: RenderExtras | None = None
    photo: PhotoPayload | None = None


@dataclass(frozen=True)
class RenderRecord:
    id: str
    content_hash: str
    template_id: str
    template_version: int
    pdf_path: str | None
    page_paths: list[str]
    thumbnail_path: str
    page_count: int
    render_ms: int
    warnings: list[str]
    cached: bool
    watermarked: bool


def _record(row: JsonDict, *, cached: bool, watermarked: bool) -> RenderRecord:
    return RenderRecord(
        id=str(row["id"]),
        content_hash=str(row["content_hash"]),
        template_id=str(row["template_id"]),
        template_version=int(row["template_version"]),
        pdf_path=row.get("pdf_path"),
        page_paths=list(row.get("pages") or []),
        thumbnail_path=str(row["thumbnail_path"]),
        page_count=int(row["page_count"]),
        render_ms=int(row["render_ms"] or 0),
        warnings=list(row.get("warnings") or []),
        cached=cached,
        watermarked=watermarked,
    )


class RenderService:
    def __init__(
        self,
        storage: BlobStorage,
        renders: RenderRepo,
        pool: JobRunner | None = None,
        *,
        max_waiting: int = 4,
        workers: int = 1,
    ) -> None:
        self._storage, self._renders, self._pool = storage, renders, pool
        self._slots = threading.BoundedSemaphore(workers + max_waiting)
        self._guard = threading.Lock()
        self._inflight: dict[str, threading.Lock] = {}

    def get_or_render(self, user_id: str, session_id: str, req: RenderRequest) -> RenderRecord:
        """Raises UnknownTemplate, RenderBusy, RenderTooLong, or the pool's RenderTimeout and
        RenderFailed (type name only: render errors can quote CV text)."""
        manifest = load_registry().get(req.template_id)
        accent, _ = validate_accent(req.accent, manifest.accent)
        extras = req.extras.model_dump(exclude_none=True) if req.extras else {}
        key = render_key(
            user_id=user_id,
            session_id=session_id,
            manifest=manifest,
            cv=req.cv,
            accent=accent,
            photo_sha256=req.photo.sha256 if req.photo and manifest.photo != "none" else None,
            locale=req.locale,
            watermark=req.watermark,
            extras=extras,
        )
        hit = self._renders.find(user_id, session_id, key)
        if hit:
            return _record(hit, cached=True, watermarked=req.watermark)
        with self._single_flight(key):
            hit = self._renders.find(user_id, session_id, key)  # another caller just finished it
            if hit:
                return _record(hit, cached=True, watermarked=req.watermark)
            return self._render(
                user_id, session_id, key, manifest.id, manifest.version, accent, req
            )

    def warm(self) -> None:
        """Run one tiny render through the pool so its child process is started and primed."""
        if self._pool is not None:
            self._pool.render(_noop)

    def _single_flight(self, key: str) -> "_Flight":
        with self._guard:
            lock = self._inflight.setdefault(key, threading.Lock())
        return _Flight(self, key, lock)

    def _render(
        self,
        user_id: str,
        session_id: str,
        key: str,
        template_id: str,
        version: int,
        accent: str,
        req: RenderRequest,
    ) -> RenderRecord:
        if not self._slots.acquire(blocking=False):
            raise RenderBusy
        try:
            view = build_view(req.cv, req.locale, req.extras)
            photo = req.photo.data_uri if req.photo else None
            job = RenderJobInput(template_id, view, req.locale, accent, photo, req.watermark)
            out = self._run(job)
        finally:
            self._slots.release()
        row = self._store(user_id, session_id, key, template_id, version, out)
        rid = self._renders.add_render(user_id, session_id, row)
        _log.info("render.done", template_id=template_id, pages=out.page_count, ms=out.render_ms)
        return _record({**row, "id": rid}, cached=False, watermarked=req.watermark)

    def _run(self, job: RenderJobInput) -> RenderJobOutput:
        try:
            if self._pool is None:
                return run_render_job(job)
            out = self._pool.render(run_render_job, job)
        except RenderTooLong:
            raise
        except Exception as exc:
            if getattr(exc, "error_type", "") == "RenderTooLong":
                raise RenderTooLong(0) from None
            raise
        assert isinstance(out, RenderJobOutput)  # noqa: S101
        return out

    def _store(
        self,
        user_id: str,
        session_id: str,
        key: str,
        template_id: str,
        version: int,
        out: RenderJobOutput,
    ) -> JsonDict:
        base = f"{user_id}/{session_id}/{key[:32]}"
        pages = [f"{base}/p{i + 1}.webp" for i in range(len(out.pages))]
        for path, data in zip(pages, out.pages, strict=True):
            self._storage.put(RENDERS_BUCKET, path, data, WEBP)
        self._storage.put(RENDERS_BUCKET, f"{base}/thumb.webp", out.thumbnail, WEBP)
        pdf_path = None
        if out.pdf is not None:
            pdf_path = f"{base}/cv.pdf"
            self._storage.put(RENDERS_BUCKET, pdf_path, out.pdf, PDF)
        return {
            "content_hash": key,
            "template_id": template_id,
            "template_version": version,
            "pdf_path": pdf_path,
            "pages": pages,
            "thumbnail_path": f"{base}/thumb.webp",
            "page_count": out.page_count,
            "render_ms": out.render_ms,
            "warnings": out.warnings,
        }


class _Flight:
    """One render per key at a time; the lock entry is dropped when nobody waits on it."""

    def __init__(self, svc: RenderService, key: str, lock: threading.Lock) -> None:
        self._svc, self._key, self._lock = svc, key, lock

    def __enter__(self) -> None:
        self._lock.acquire()

    def __exit__(self, *exc: object) -> None:
        self._lock.release()
        with self._svc._guard:  # noqa: SLF001
            if not self._lock.locked():
                self._svc._inflight.pop(self._key, None)  # noqa: SLF001
