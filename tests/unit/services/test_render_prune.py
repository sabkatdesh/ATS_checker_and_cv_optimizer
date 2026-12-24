"""Old preview renders are removed; the current one, the newest and letters stay."""

import asyncio
from datetime import UTC, datetime, timedelta

from app.config.settings import AppSettings
from app.container import Container
from app.ports.blob_storage import RENDERS_BUCKET
from app.services.render_prune import prune_renders
from app.workers import reaper_rules
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A

NOW = datetime(2026, 6, 1, tzinfo=UTC)


def _world(n=6):
    backend = FakeBackend()
    c = Container(AppSettings(_env_file=None, env="test"), **backend.repos())
    sid = backend.sessions.seed(USER_A, status="succeeded")
    ids = []
    for i in range(n):
        base = f"{USER_A}/{sid}/k{i}"
        row = {
            "content_hash": f"h{i}",
            "template_id": "classic",
            "template_version": 1,
            "pdf_path": f"{base}/cv.pdf",
            "pages": [f"{base}/p1.webp"],
            "thumbnail_path": f"{base}/thumb.webp",
            "page_count": 1,
            "render_ms": 1,
            "warnings": [],
        }
        for path in (row["pdf_path"], row["thumbnail_path"], *row["pages"]):
            backend.storage.put(RENDERS_BUCKET, path, b"x", "application/pdf")
        rid = backend.renders.add_render(USER_A, sid, row)
        backend.renders.rows[rid]["created_at"] = NOW - timedelta(days=10) + timedelta(hours=i)
        ids.append(rid)
    return backend, c, sid, ids


def _left(backend):
    return {r["content_hash"] for r in backend.renders.rows.values()}


def test_keeps_the_current_and_the_three_newest():
    backend, c, sid, ids = _world()
    backend.sessions.update(USER_A, sid, current_render_id=ids[0])
    assert prune_renders(c, NOW) == 2
    assert _left(backend) == {"h0", "h3", "h4", "h5"}
    paths = {p for _, p in backend.storage.objects}
    assert not any("/k1/" in p or "/k2/" in p for p in paths) and len(paths) == 12


def test_recent_renders_and_letters_stay():
    backend, c, sid, ids = _world()
    backend.renders.rows[ids[0]]["template_id"] = "cover_letter"
    backend.renders.rows[ids[1]]["created_at"] = NOW - timedelta(hours=1)
    assert prune_renders(c, NOW) == 2  # h1 is recent and counts among the newest
    assert _left(backend) == {"h0", "h1", "h4", "h5"}


def test_a_failed_file_delete_keeps_the_row(monkeypatch):
    backend, c, sid, ids = _world()

    def broken(bucket, paths):
        raise RuntimeError("down")

    monkeypatch.setattr(backend.storage, "delete", broken)
    assert prune_renders(c, NOW) == 0 and len(backend.renders.rows) == 6


def test_the_reaper_prunes_on_the_hour_only():
    backend, c, sid, ids = _world()
    backend.clock.now = lambda: NOW.replace(minute=1)
    assert not asyncio.run(reaper_rules.renders({"c": c}))
    backend.clock.now = lambda: NOW
    assert asyncio.run(reaper_rules.renders({"c": c})) == {"renders_pruned": 3}
