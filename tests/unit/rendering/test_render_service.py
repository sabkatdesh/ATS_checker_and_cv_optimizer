"""RenderService: cache hits do not render, one render per key, storage layout, busy limit."""

import threading
import time
from typing import Any

import pytest

from app.domain.credits.errors import UnknownTemplate
from app.rendering import render_service as rs
from app.rendering.overflow import RenderTooLong
from app.rendering.registry import load_registry
from app.rendering.render_service import PhotoPayload, RenderBusy, RenderRequest, RenderService
from tests.fakes.fake_blob_storage import FakeBlobStorage
from tests.fakes.memory_session_repos import MemoryRenderRepo

CV = {
    "meta": {"full_name": "Ana Karim", "email": "a@x.com"},
    "professional_summary": "Builds reliable systems.",
    "work_experience": [
        {
            "job_title": "Engineer",
            "company_name": "Acme",
            "start_date": "2020-01-01",
            "responsibilities": ["Shipped it"],
        }
    ],
}
U, S = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


class CountingPool:
    def __init__(self, delay: float = 0.0, error: Exception | None = None) -> None:
        self.calls = 0
        self.delay, self.error = delay, error

    def render(self, fn: Any, *args: Any) -> Any:
        self.calls += 1
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return fn(*args)


def service(pool: Any = None, **kw: Any) -> tuple[RenderService, FakeBlobStorage, MemoryRenderRepo]:
    storage, repo = FakeBlobStorage(), MemoryRenderRepo()
    return RenderService(storage, repo, pool, **kw), storage, repo


def test_miss_renders_and_stores_pdf_pages_and_thumbnail_under_the_user_prefix() -> None:
    svc, storage, repo = service()
    rec = svc.get_or_render(U, S, RenderRequest("classic", CV))
    assert not rec.cached and rec.page_count == 1 and rec.pdf_path and rec.warnings == []
    paths = sorted(k[1] for k in storage.objects)
    assert all(p.startswith(f"{U}/{S}/") for p in paths) and len(paths) == 3
    assert rec.pdf_path in paths and rec.thumbnail_path in paths
    assert storage.objects[("renders", rec.pdf_path)][1] == "application/pdf"
    row = repo.rows[rec.id]
    assert row["template_version"] >= 1 and row["page_count"] == 1


def test_second_identical_request_is_a_cache_hit_without_rendering() -> None:
    pool = CountingPool()
    svc, storage, _ = service(pool)
    first = svc.get_or_render(U, S, RenderRequest("classic", CV))
    stored = len(storage.objects)
    second = svc.get_or_render(U, S, RenderRequest("classic", CV))
    assert second.cached and second.id == first.id and pool.calls == 1
    assert len(storage.objects) == stored


def test_each_changed_input_renders_again() -> None:
    pool = CountingPool()
    svc, _, _ = service(pool)
    svc.get_or_render(U, S, RenderRequest("classic", CV))
    svc.get_or_render(
        U, S, RenderRequest("classic", CV, accent=load_registry().get("classic").accent.palette[1])
    )
    svc.get_or_render(U, S, RenderRequest("classic", {**CV, "professional_summary": "Other."}))
    svc.get_or_render(U, S, RenderRequest("elegant", CV))
    svc.get_or_render(U, S, RenderRequest("classic", CV, locale="bn"))
    assert pool.calls == 5


def test_an_unknown_accent_uses_the_default_and_shares_the_cache() -> None:
    pool = CountingPool()
    svc, _, _ = service(pool)
    svc.get_or_render(U, S, RenderRequest("classic", CV))
    svc.get_or_render(U, S, RenderRequest("classic", CV, accent="red;}body{display:none"))
    assert pool.calls == 1


def test_manifest_version_bump_is_a_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.rendering.registry import TemplateRegistry, load_registry

    pool = CountingPool()
    svc, _, _ = service(pool)
    svc.get_or_render(U, S, RenderRequest("classic", CV))
    reg = load_registry()
    bumped = reg.get("classic").model_copy(update={"version": reg.get("classic").version + 1})
    others = [m for m in reg.active() if m.id != "classic"]
    monkeypatch.setattr(rs, "load_registry", lambda: TemplateRegistry([bumped, *others], {}))
    svc.get_or_render(U, S, RenderRequest("classic", CV))
    assert pool.calls == 2


def test_five_concurrent_identical_requests_render_once() -> None:
    pool = CountingPool(delay=0.4)
    svc, _, repo = service(pool, max_waiting=8)
    results: list[Any] = []
    threads = [
        threading.Thread(
            target=lambda: results.append(svc.get_or_render(U, S, RenderRequest("classic", CV)))
        )
        for _ in range(5)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert pool.calls == 1 and len(results) == 5 and len({r.id for r in results}) == 1
    assert len(repo.rows) == 1


def test_watermark_means_no_pdf_and_is_its_own_cache_entry() -> None:
    svc, storage, _ = service()
    plain = svc.get_or_render(U, S, RenderRequest("classic", CV))
    marked = svc.get_or_render(U, S, RenderRequest("classic", CV, watermark=True))
    assert marked.pdf_path is None and marked.watermarked and marked.id != plain.id
    assert sum(1 for k in storage.objects if k[1].endswith("cv.pdf")) == 1


def test_photo_changes_the_key_only_for_templates_that_show_one() -> None:
    pool = CountingPool()
    svc, _, _ = service(pool)
    photo = PhotoPayload("a" * 64, "data:image/webp;base64,AAAA")
    svc.get_or_render(U, S, RenderRequest("classic", CV))
    svc.get_or_render(U, S, RenderRequest("classic", CV, photo=photo))
    assert pool.calls == 1  # classic never prints a photo
    svc.get_or_render(U, S, RenderRequest("elegant", CV))
    svc.get_or_render(U, S, RenderRequest("elegant", CV, photo=photo))
    assert pool.calls == 3


def test_busy_when_the_queue_is_full() -> None:
    svc, _, _ = service(CountingPool(delay=0.6), max_waiting=0, workers=1)
    first = threading.Thread(target=lambda: svc.get_or_render(U, S, RenderRequest("classic", CV)))
    first.start()
    time.sleep(0.2)
    with pytest.raises(RenderBusy):
        svc.get_or_render(U, S, RenderRequest("elegant", CV))
    first.join()
    svc.get_or_render(U, S, RenderRequest("elegant", CV))  # the slot is free again


def test_unknown_template_raises() -> None:
    with pytest.raises(UnknownTemplate):
        service()[0].get_or_render(U, S, RenderRequest("nope", CV))


def test_pool_failure_type_survives_and_nothing_is_stored() -> None:
    from app.rendering.process_pool import RenderFailed, RenderTimeout

    svc, storage, repo = service(CountingPool(error=RenderTimeout("t")))
    with pytest.raises(RenderTimeout):
        svc.get_or_render(U, S, RenderRequest("classic", CV))
    assert storage.objects == {} and repo.rows == {}
    svc2, _, _ = service(CountingPool(error=RenderFailed("RenderTooLong")))
    with pytest.raises(RenderTooLong):
        svc2.get_or_render(U, S, RenderRequest("classic", CV))


def test_another_users_row_is_never_reused() -> None:
    svc, _, repo = service()
    mine = svc.get_or_render(U, S, RenderRequest("classic", CV))
    other = svc.get_or_render(
        "33333333-3333-3333-3333-333333333333", S, RenderRequest("classic", CV)
    )
    assert other.id != mine.id and not other.cached and len(repo.rows) == 2


def test_render_errors_do_not_log_cv_text(capfd: pytest.CaptureFixture[str]) -> None:
    svc, _, _ = service(CountingPool(error=RuntimeError("Ana Karim secret")))
    with pytest.raises(RuntimeError):
        svc.get_or_render(U, S, RenderRequest("classic", CV))
    captured = capfd.readouterr()
    assert "Ana Karim" not in captured.out + captured.err
