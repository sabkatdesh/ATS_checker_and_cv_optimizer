"""The daily upkeep: keep the promised retention periods and watch the free-tier limits.

Each rule runs on its own, so one failure does not stop the others.
"""

from calendar import monthrange
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

import structlog

from app.observability.alerts import alert, alert_warning
from app.ports.account import AccountRepo
from app.ports.blob_storage import RENDERS_BUCKET
from app.services.account_export import EXPORTS_BUCKET

_log = structlog.get_logger("maintenance")

INACTIVE_PDF_DAYS = 180
LLM_CALL_MONTHS = 13
SIGNUP_GUARD_DAYS = 30
IDEMPOTENCY_HOURS = 24
EXPORT_HOURS = 24
BATCH = 200
_MB = 1024 * 1024


class RetentionRepo(Protocol):
    def stale_free_renders(self, inactive_since: datetime, limit: int) -> list[dict[str, Any]]: ...

    def delete_render(self, render_id: str) -> None: ...

    def delete_llm_calls(self, before: datetime) -> int: ...

    def delete_signup_guards(self, before: datetime) -> int: ...

    def database_bytes(self) -> int: ...

    def storage_bytes(self) -> int: ...


class Deletes(Protocol):
    def delete(self, bucket: str, paths: list[str]) -> None: ...


@dataclass(frozen=True)
class RetentionDeps:
    repo: RetentionRepo
    storage: Deletes
    accounts: AccountRepo
    purge_idempotency: Callable[[int], int]
    check_ledger: Callable[[], int]
    db_limit_mb: int
    storage_limit_mb: int


@dataclass
class RetentionReport:
    removed: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    ledger_ok: bool = True


def months_before(at: datetime, months: int) -> datetime:
    total = at.year * 12 + at.month - 1 - months
    year, month = divmod(total, 12)
    day = min(at.day, monthrange(year, month + 1)[1])
    return at.replace(year=year, month=month + 1, day=day)


def _old_pdfs(d: RetentionDeps, now: datetime) -> int:
    removed, errors = 0, 0
    for row in d.repo.stale_free_renders(now - timedelta(days=INACTIVE_PDF_DAYS), BATCH):
        paths = [p for p in (row["pdf_path"], row["thumbnail_path"], *(row["pages"] or [])) if p]
        try:
            d.storage.delete(RENDERS_BUCKET, paths)
        except Exception:  # the row stays, so the next run tries again
            errors += 1
            continue
        d.repo.delete_render(str(row["id"]))
        removed += 1
    if errors:
        raise RuntimeError(f"{errors} renders kept")
    return removed


def _old_exports(d: RetentionDeps, now: datetime) -> int:
    old = d.accounts.old_exports(now - timedelta(hours=EXPORT_HOURS), BATCH)
    for export in old:  # a failure keeps the row, so the next run tries again
        d.storage.delete(EXPORTS_BUCKET, [export.path])
        d.accounts.delete_export(export.id)
    return len(old)


def _watch_size(name: str, used: int, limit_mb: int) -> None:
    percent = used * 100 // (limit_mb * _MB)
    if percent >= 85:
        alert(f"limits.{name}_85", percent=percent)
    elif percent >= 70:
        alert_warning(f"limits.{name}_70", percent=percent)


def run_retention(d: RetentionDeps, now: datetime) -> RetentionReport:
    report = RetentionReport()

    def ledger() -> int:
        report.ledger_ok = d.check_ledger() == 0
        return 0

    def sizes() -> int:
        _watch_size("database", d.repo.database_bytes(), d.db_limit_mb)
        _watch_size("storage", d.repo.storage_bytes(), d.storage_limit_mb)
        return 0

    rules: dict[str, Callable[[], int]] = {
        "old_pdfs": lambda: _old_pdfs(d, now),
        "llm_calls": lambda: d.repo.delete_llm_calls(months_before(now, LLM_CALL_MONTHS)),
        "idempotency_keys": lambda: d.purge_idempotency(IDEMPOTENCY_HOURS),
        "signup_guards": lambda: d.repo.delete_signup_guards(
            now - timedelta(days=SIGNUP_GUARD_DAYS)
        ),
        "exports": lambda: _old_exports(d, now),
        "ledger": ledger,
        "sizes": sizes,
    }
    for name, rule in rules.items():
        try:
            report.removed[name] = rule()
        except Exception as exc:  # the type only
            _log.warning("maintenance.rule_failed", rule=name, error_type=type(exc).__name__)
            report.failed.append(name)
    if report.failed:
        alert("maintenance.failed", rules=report.failed)
    _log.info("maintenance.done", removed=report.removed, failed=report.failed)
    return report
