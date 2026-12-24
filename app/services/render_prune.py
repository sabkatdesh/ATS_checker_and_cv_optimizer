"""Every preview and edit makes a cached render; old ones are removed to bound storage."""

from datetime import datetime, timedelta

import structlog

from app.container import Container
from app.ports.blob_storage import RENDERS_BUCKET

_log = structlog.get_logger("storage")


def prune_renders(
    c: Container,
    now: datetime,
    *,
    keep: int = 3,
    older_than: timedelta = timedelta(hours=24),
    limit: int = 100,
) -> int:
    """Delete files first, then the row: a failure leaves the row for the next run."""
    removed = 0
    for row in c.renders.prunable(now - older_than, keep, limit):
        paths = [p for p in (row["pdf_path"], row["thumbnail_path"], *(row["pages"] or [])) if p]
        try:
            c.storage.delete(RENDERS_BUCKET, paths)
            removed += c.renders.delete_render(str(row["id"]))
        except Exception as exc:  # the type only: paths are personal data
            _log.warning("render_prune.failed", error_type=type(exc).__name__)
    return removed
