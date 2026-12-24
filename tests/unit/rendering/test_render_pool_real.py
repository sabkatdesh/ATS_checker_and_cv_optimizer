"""The real service in a real spawned pool child: job objects pickle, the child is warmed once."""

import time

from app.rendering.process_pool import RenderPool
from app.rendering.render_job import warm_child
from app.rendering.render_service import RenderRequest, RenderService
from tests.fakes.fake_blob_storage import FakeBlobStorage
from tests.fakes.memory_session_repos import MemoryRenderRepo

CV = {"meta": {"full_name": "Ana Karim"}, "professional_summary": "Builds systems."}
U, S = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def test_a_render_in_a_warm_child_process_works_and_is_fast_after_warming() -> None:
    pool = RenderPool(max_workers=1, timeout_s=60, initializer=warm_child)
    try:
        svc = RenderService(FakeBlobStorage(), MemoryRenderRepo(), pool, workers=1)
        started = time.perf_counter()
        svc.warm()
        warm_s = time.perf_counter() - started
        first = time.perf_counter()
        record = svc.get_or_render(U, S, RenderRequest("classic", CV))
        render_s = time.perf_counter() - first
        assert record.page_count == 1 and record.pdf_path and not record.cached
        # The imports, fonts and templates were paid for during warming, not by the request.
        assert render_s < warm_s + 2.0
        again = svc.get_or_render(U, S, RenderRequest("classic", CV))
        assert again.cached and again.id == record.id
    finally:
        pool.close()
