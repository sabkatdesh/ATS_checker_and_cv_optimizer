"""The daily upkeep job (21:00 UTC, the small hours in Dhaka)."""

import asyncio
from typing import Any

from app.adapters.db.retention_repo import PgRetentionRepo
from app.container import Container
from app.services.retention import RetentionDeps, RetentionReport, run_retention
from scripts.check_ledger import check


def retention_deps(c: Container) -> RetentionDeps:
    return RetentionDeps(
        repo=PgRetentionRepo(lambda: c.pool),
        storage=c.storage,
        accounts=c.accounts,
        purge_idempotency=c.idempotency.purge_older_than,
        check_ledger=lambda: check(c.ledger_audit),
        db_limit_mb=c.settings.ops.db_limit_mb,
        storage_limit_mb=c.settings.ops.storage_limit_mb,
    )


def _run(c: Container) -> RetentionReport:
    return run_retention(retention_deps(c), c.job_clock.now())


async def maintenance(ctx: dict[str, Any]) -> None:
    await asyncio.to_thread(_run, ctx["c"])
