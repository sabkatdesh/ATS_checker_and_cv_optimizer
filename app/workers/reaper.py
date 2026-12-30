"""The reaper: once a minute it heals from Postgres whatever a crash or a Redis loss left behind.

Each rule runs on its own: an error is logged by type and counted, and the next rule still runs.
Arq starts one reaper per tick, but the rules do not rely on it: every state change is a
compare-and-set and the ledger settles a hold once, so two reapers at once do the work once.
"""

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.workers import reaper_accounts, reaper_repair, reaper_rules

_log = structlog.get_logger("reaper")

# In order: a job a rule moves is not touched again in the same pass, except that a session
# must be closed before its job's hold is settled (a lost delivery costs nothing).
RULES: tuple[tuple[str, Callable[[dict[str, Any]], Awaitable[Counter[str]]]], ...] = (
    ("stale", reaper_rules.stale),
    ("queued", reaper_rules.queued),
    ("cancelling", reaper_rules.cancelling),
    ("sessions", reaper_repair.sessions),
    ("expired", reaper_rules.expired),
    ("orphans", reaper_repair.orphans),
    ("stray_holds", reaper_repair.stray_holds),
    ("events", reaper_repair.events),
    ("results", reaper_repair.results),
    ("checkpoints", reaper_repair.checkpoints),
    ("renders", reaper_rules.renders),
    ("accounts", reaper_accounts.accounts),
)


@dataclass(frozen=True)
class ReapReport:
    counts: dict[str, int] = field(default_factory=dict)  # what was done, by outcome
    errors: int = 0  # failed rules, and jobs a rule could not handle


async def reap(ctx: dict[str, Any]) -> ReapReport:
    """ctx["c"] is the Container; ctx["reaper_seen"] (a set) remembers orphans between passes."""
    counts: Counter[str] = Counter()
    for name, rule in RULES:
        try:
            counts.update(await rule(ctx))
        except Exception as exc:  # never the exception text
            _log.error("reaper.rule_failed", rule=name, error_type=type(exc).__name__)
            counts["errors"] += 1
    errors = counts.pop("errors", 0)
    if counts or errors:
        _log.info("reaper.done", errors=errors, **counts)
    return ReapReport(dict(counts), errors)
