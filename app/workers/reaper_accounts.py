"""Once an hour: delete the accounts whose seven days have passed."""

import asyncio
from collections import Counter
from typing import Any

from app.services.account import purge_due
from app.services.account_purge import purge_account


async def accounts(ctx: dict[str, Any]) -> Counter[str]:
    c = ctx["c"]
    now = c.job_clock.now()
    if now.minute != 0:
        return Counter()
    purged, failed = await asyncio.to_thread(
        purge_due, c.accounts, lambda uid: purge_account(uid, c.purge_deps()), now
    )
    return +Counter(accounts_purged=purged, errors=failed)
