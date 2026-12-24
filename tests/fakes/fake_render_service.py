"""RenderService stand-in for API tests: records requests, stores fake objects, can fail."""

from typing import Any

from app.ports.blob_storage import RENDERS_BUCKET, BlobStorage
from app.rendering.render_service import RenderRecord, RenderRequest


class FakeRenderService:
    def __init__(self, renders: Any, storage: BlobStorage) -> None:
        self.renders, self.storage = renders, storage
        self.calls: list[tuple[str, str, RenderRequest]] = []
        self.error: Exception | None = None
        self.pages = 2

    def get_or_render(self, user_id: str, session_id: str, req: RenderRequest) -> RenderRecord:
        self.calls.append((user_id, session_id, req))
        if self.error is not None:
            raise self.error
        key = f"{req.template_id}-{req.accent}-{req.locale}-{req.watermark}-{session_id}"
        base = f"{user_id}/{session_id}/{abs(hash(key))}"
        hit = self.renders.find(user_id, session_id, key)
        if hit:
            return self._record(hit, cached=True, req=req)
        pdf = None if req.watermark else f"{base}/cv.pdf"
        pages = [f"{base}/p{i + 1}.webp" for i in range(self.pages)]
        self.storage.put(RENDERS_BUCKET, f"{base}/thumb.webp", b"thumb", "image/webp")
        row = {
            "content_hash": key,
            "template_id": req.template_id,
            "template_version": 1,
            "pdf_path": pdf,
            "pages": pages,
            "thumbnail_path": f"{base}/thumb.webp",
            "page_count": self.pages,
            "render_ms": 5,
            "warnings": [],
        }
        rid = self.renders.add_render(user_id, session_id, row)
        return self._record({**row, "id": rid}, cached=False, req=req)

    @staticmethod
    def _record(row: dict[str, Any], *, cached: bool, req: RenderRequest) -> RenderRecord:
        return RenderRecord(
            id=str(row["id"]),
            content_hash=row["content_hash"],
            template_id=row["template_id"],
            template_version=row["template_version"],
            pdf_path=row["pdf_path"],
            page_paths=list(row["pages"]),
            thumbnail_path=row["thumbnail_path"],
            page_count=row["page_count"],
            render_ms=row["render_ms"],
            warnings=[],
            cached=cached,
            watermarked=req.watermark,
        )

    def warm(self) -> None:
        return None
